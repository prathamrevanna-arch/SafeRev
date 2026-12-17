from __future__ import annotations

import math
import tempfile
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice, pairwise
from pathlib import Path
from typing import Any, Literal

import ezdxf
from ezdxf import recover, units
from ezdxf.path import make_path

from backend.app.db import connect
from backend.app.models.layout import (
    ElementType,
    GeometryKind,
    LayoutDocument,
    geometry_compatible,
)

MAX_DXF_BYTES = 20 * 1024 * 1024
MAX_STAGED_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_ENTITIES = 10_000
MAX_VERTICES_PER_ENTITY = 8_192
MAX_INSERT_DEPTH = 8
STAGING_TTL = timedelta(minutes=15)
CURVE_FLATTENING_ERROR_M = 0.005
PLANAR_TOLERANCE_M = 0.001

SUPPORTED_DXF_TYPES = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "INSERT"}
SUPPORTED_ELEMENT_TYPES = {
    "wall",
    "room",
    "corridor",
    "door",
    "furniture",
    "equipment",
    "exit",
    "exit_route",
}


class DxfImportError(ValueError):
    """The uploaded DXF cannot safely become a supported 2D layout."""


class StagedDxfError(DxfImportError):
    """A staged DXF is missing, expired, or belongs to another project."""


class StagedDxfExpired(StagedDxfError):
    """The staged DXF passed its short-lived retention window."""


class StagedDxfProjectMismatch(StagedDxfError):
    """The staged DXF belongs to a different project."""


@dataclass(frozen=True)
class DxfItem:
    entity: Any
    entity_type: str
    layer: str
    source_handle: str


@dataclass(frozen=True)
class StagedDxf:
    project_id: str
    filename: str
    content: bytes
    expires_at: datetime


def _read_document(content: bytes) -> tuple[Any, list[str]]:
    """Read an immutable byte copy, trying ezdxf recovery only after normal parsing fails."""
    temporary_path: Path | None = None
    warnings: list[str] = []
    try:
        with tempfile.NamedTemporaryFile(
            prefix="fireplan-dxf-", suffix=".dxf", delete=False
        ) as stream:
            stream.write(content)
            temporary_path = Path(stream.name)
        try:
            return ezdxf.readfile(temporary_path), warnings
        except (ezdxf.DXFError, OSError, UnicodeError, ValueError) as initial_error:
            try:
                document, auditor = recover.readfile(temporary_path)
            except Exception as recovery_error:
                raise DxfImportError(
                    "The file is not a readable DXF drawing."
                ) from recovery_error
            warnings.append(
                "The DXF parser recovered the drawing; review its layers and geometry before use."
            )
            if auditor.has_errors:
                warnings.append(
                    "DXF recovery reported structural errors; some entities may have been skipped."
                )
            if not document.modelspace():
                raise DxfImportError(
                    "The recovered DXF has no model-space entities."
                ) from initial_error
            return document, warnings
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _unit_info(document: Any) -> tuple[int, str, float | None]:
    code = int(document.header.get("$INSUNITS", 0) or 0)
    try:
        name = units.unit_name(code)
    except (KeyError, TypeError, ValueError):
        name = f"Unknown unit code {code}"
    try:
        meters_per_unit = (
            float(units.conversion_factor(code, units.M)) if code else None
        )
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        meters_per_unit = None
    if meters_per_unit is not None and (
        not math.isfinite(meters_per_unit) or meters_per_unit <= 0
    ):
        meters_per_unit = None
    return code, name, meters_per_unit


def _expanded_items(document: Any, warnings: list[str]):
    visited = 0

    def expand(entity: Any, layer: str, handle: str, depth: int):
        nonlocal visited
        visited += 1
        if visited > MAX_EXPANDED_ENTITIES:
            raise DxfImportError(
                f"The drawing expands to more than {MAX_EXPANDED_ENTITIES} entities; import was stopped."
            )
        kind = entity.dxftype()
        if kind != "INSERT":
            yield DxfItem(entity, kind, layer, handle)
            return

        yield DxfItem(entity, kind, layer, handle)
        if depth >= MAX_INSERT_DEPTH:
            warnings.append(
                f"Nested INSERT depth exceeded {MAX_INSERT_DEPTH} on layer '{layer}'; deeper content was skipped."
            )
            return

        def skipped(_entity: Any, reason: str) -> None:
            warnings.append(
                f"An INSERT on layer '{layer}' contains content ezdxf could not expand: {reason}."
            )

        try:
            children = entity.virtual_entities(skipped_entity_callback=skipped)
            for child_index, child in enumerate(children):
                child_layer = str(child.dxf.get("layer", "0") or "0")
                if child_layer == "0":
                    child_layer = layer
                yield from expand(
                    child, child_layer, f"{handle}/{child_index}", depth + 1
                )
        except DxfImportError:
            raise
        except Exception as exc:  # noqa: BLE001 - an unusable block must not crash the whole API
            warnings.append(
                f"An INSERT on layer '{layer}' could not be fully expanded ({type(exc).__name__}); its contents were skipped."
            )

    for index, entity in enumerate(document.modelspace()):
        layer = str(entity.dxf.get("layer", "0") or "0")
        handle = str(entity.dxf.get("handle", "") or f"MODELSPACE-{index}")
        yield from expand(entity, layer, handle, 0)


def inspect_dxf(content: bytes) -> dict[str, Any]:
    if not content:
        raise DxfImportError("The uploaded DXF is empty.")
    if len(content) > MAX_DXF_BYTES:
        raise DxfImportError(
            f"The DXF exceeds the {MAX_DXF_BYTES // (1024 * 1024)} MiB upload limit."
        )

    document, warnings = _read_document(content)
    unit_code, unit_name, meters_per_unit = _unit_info(document)
    type_counts: Counter[str] = Counter()
    layer_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for item in _expanded_items(document, warnings):
        type_counts[item.entity_type] += 1
        layer_counts[item.layer][item.entity_type] += 1

    unsupported = {
        kind: count
        for kind, count in sorted(type_counts.items())
        if kind not in SUPPORTED_DXF_TYPES
    }
    supported = {
        kind: count
        for kind, count in sorted(type_counts.items())
        if kind in SUPPORTED_DXF_TYPES
    }
    for layer, counts in sorted(layer_counts.items()):
        for kind, count in sorted(counts.items()):
            if kind not in SUPPORTED_DXF_TYPES:
                warnings.append(
                    f"Skipped {count} unsupported {kind} entity/entities on layer '{layer}'."
                )
    if meters_per_unit is None:
        warnings.append(
            "The drawing units are unitless or unrecognized; provide unit_scale in meters per drawing unit during import."
        )

    layer_names = sorted(
        {str(layer.dxf.name) for layer in document.layers} | set(layer_counts)
    )
    layers = [
        {
            "name": name,
            "entity_counts": dict(sorted(layer_counts.get(name, {}).items())),
            "supported_entity_count": sum(
                count
                for kind, count in layer_counts.get(name, {}).items()
                if kind in SUPPORTED_DXF_TYPES
            ),
            "requires_mapping": any(
                kind in SUPPORTED_DXF_TYPES and kind != "INSERT" and count > 0
                for kind, count in layer_counts.get(name, {}).items()
            ),
        }
        for name in layer_names
    ]
    warnings.extend(
        f"Map layer '{layer['name']}' to a layout element type during import."
        for layer in layers
        if layer["requires_mapping"]
    )
    return {
        "filename": "",
        "size_bytes": len(content),
        "source_unit_code": unit_code,
        "source_unit_name": unit_name,
        "meters_per_unit": meters_per_unit,
        "layers": layers,
        "supported_entity_counts": supported,
        "unsupported_entity_counts": unsupported,
        "entity_count": sum(type_counts.values()),
        "warnings": list(dict.fromkeys(warnings)),
    }


def stage_dxf(
    project_id: str, filename: str, content: bytes
) -> tuple[str, dict[str, Any], datetime]:
    inspection = inspect_dxf(content)
    inspection["filename"] = Path(filename).name
    now = datetime.now(UTC)
    expires_at = now + STAGING_TTL
    temp_file_id = str(uuid.uuid4())
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS staging(id TEXT PRIMARY KEY, project TEXT, name TEXT, content BLOB, expires REAL)"
        )
        db.execute("DELETE FROM staging WHERE expires<=?", (now.timestamp(),))
        if (
            db.execute(
                "SELECT coalesce(sum(length(content)),0) FROM staging"
            ).fetchone()[0]
            + len(content)
            > MAX_STAGED_BYTES
        ):
            raise DxfImportError("Temporary DXF staging is full. Try later.")
        db.execute(
            "INSERT INTO staging VALUES(?,?,?,?,?)",
            (
                temp_file_id,
                project_id,
                Path(filename).name,
                content,
                expires_at.timestamp(),
            ),
        )
    return temp_file_id, inspection, expires_at


def get_staged_dxf(temp_file_id: str, project_id: str) -> StagedDxf:
    with connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS staging(id TEXT PRIMARY KEY, project TEXT, name TEXT, content BLOB, expires REAL)"
        )
        row = db.execute("SELECT * FROM staging WHERE id=?", (temp_file_id,)).fetchone()
    if not row:
        raise StagedDxfError(
            "The staged DXF was not found or has expired. Inspect the file again."
        )
    if row["project"] != project_id:
        raise StagedDxfProjectMismatch("The staged DXF belongs to a different project.")
    expiry = datetime.fromtimestamp(row["expires"], UTC)
    if expiry <= datetime.now(UTC):
        discard_staged_dxf(temp_file_id)
        raise StagedDxfExpired("The staged DXF has expired. Inspect the file again.")
    return StagedDxf(project_id, row["name"], row["content"], expiry)


def discard_staged_dxf(temp_file_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM staging WHERE id=?", (temp_file_id,))


def _path_points(entity: Any, scale: float) -> list[tuple[float, float, float]]:
    path = make_path(entity)
    tolerance = CURVE_FLATTENING_ERROR_M / scale
    raw_points = list(
        islice(path.flattening(distance=tolerance), MAX_VERTICES_PER_ENTITY + 1)
    )
    if len(raw_points) > MAX_VERTICES_PER_ENTITY:
        raise DxfImportError(
            f"Entity {entity.dxftype()} has too many curve segments to import safely."
        )
    return [(float(point.x), float(point.y), float(point.z)) for point in raw_points]


def _geometry_for(
    item: DxfItem, scale: float, warnings: list[str]
) -> tuple[GeometryKind, Any] | None:
    entity = item.entity
    if item.entity_type == "LINE":
        raw = [entity.dxf.start, entity.dxf.end]
        points = [(float(point.x), float(point.y), float(point.z)) for point in raw]
        closed = False
    elif item.entity_type in {"LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE"}:
        try:
            points = _path_points(entity, scale)
        except (ValueError, TypeError, DxfImportError) as exc:
            warnings.append(
                f"Skipped {item.entity_type} {item.source_handle} on layer '{item.layer}': {exc}"
            )
            return None
        closed = item.entity_type == "CIRCLE" or (
            item.entity_type in {"LWPOLYLINE", "POLYLINE"}
            and bool(getattr(entity, "closed", False))
        )
    else:
        return None

    if not points:
        warnings.append(
            f"Skipped empty {item.entity_type} {item.source_handle} on layer '{item.layer}'."
        )
        return None
    z_values = [point[2] for point in points]
    if (max(z_values) - min(z_values)) * scale > PLANAR_TOLERANCE_M:
        warnings.append(
            f"Skipped non-planar {item.entity_type} {item.source_handle} on layer '{item.layer}'; the layout model is 2D."
        )
        return None
    if abs(z_values[0] * scale) > PLANAR_TOLERANCE_M:
        warnings.append(
            f"Projected {item.entity_type} {item.source_handle} from elevation {z_values[0] * scale:g} m onto the 2D plan."
        )

    xy = [(x * scale, y * scale) for x, y, _ in points]
    compact: list[tuple[float, float]] = []
    for point in xy:
        if not compact or math.dist(compact[-1], point) > 1e-9:
            compact.append(point)
    if closed:
        if len(compact) < 3:
            warnings.append(
                f"Skipped closed {item.entity_type} {item.source_handle}; it has fewer than three distinct vertices."
            )
            return None
        if math.dist(compact[0], compact[-1]) > 1e-9:
            compact.append(compact[0])
        if len(compact) < 4:
            warnings.append(
                f"Skipped closed {item.entity_type} {item.source_handle}; it has too few ring points."
            )
            return None
        return "polygon", [compact]
    if len(compact) < 2:
        warnings.append(
            f"Skipped zero-length {item.entity_type} {item.source_handle} on layer '{item.layer}'."
        )
        return None
    return "linestring", compact


def _coordinates(geometry_kind: str, coordinates: Any):
    if geometry_kind == "point":
        return [coordinates]
    if geometry_kind == "linestring":
        return coordinates
    return [point for ring in coordinates for point in ring]


def _bounds(elements: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    points = [
        point
        for element in elements
        for point in _coordinates(
            element["geometry"]["kind"], element["geometry"]["coordinates"]
        )
    ]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if max_x - min_x < 1e-6:
        min_x -= 0.5
        max_x += 0.5
    if max_y - min_y < 1e-6:
        min_y -= 0.5
        max_y += 0.5
    return min_x, min_y, max_x, max_y


def import_staged_dxf(
    staged: StagedDxf,
    *,
    version_label: Literal["A", "B"],
    unit_scale: float | None,
    layer_map: dict[str, ElementType],
) -> tuple[LayoutDocument, list[str], float]:
    document, warnings = _read_document(staged.content)
    _, unit_name, detected_scale = _unit_info(document)
    scale = unit_scale if unit_scale is not None else detected_scale
    if scale is None:
        raise DxfImportError(
            "The drawing units are unknown; provide unit_scale in meters per drawing unit."
        )
    if not math.isfinite(scale) or scale <= 0:
        raise DxfImportError(
            "unit_scale must be a finite positive number of meters per drawing unit."
        )
    if (
        unit_scale is not None
        and detected_scale is not None
        and not math.isclose(unit_scale, detected_scale, rel_tol=1e-9)
    ):
        warnings.append(
            f"Used the supplied unit_scale ({unit_scale:g} m/unit) instead of the DXF header units ({unit_name}, {detected_scale:g} m/unit)."
        )
    elif unit_scale is not None and detected_scale is None:
        warnings.append(
            f"Used the supplied unit_scale ({unit_scale:g} m/unit) because the DXF has no recognized unit setting."
        )

    for layer, element_type in layer_map.items():
        if element_type not in SUPPORTED_ELEMENT_TYPES:
            raise DxfImportError(
                f"Layer '{layer}' maps to unsupported element type '{element_type}'."
            )

    elements: list[dict[str, Any]] = []
    identifiers: Counter[str] = Counter()
    for item in _expanded_items(document, warnings):
        if item.entity_type == "INSERT":
            continue
        if item.entity_type not in SUPPORTED_DXF_TYPES:
            warnings.append(
                f"Skipped unsupported {item.entity_type} entity {item.source_handle} on layer '{item.layer}'."
            )
            continue
        element_type = layer_map.get(item.layer)
        if element_type is None:
            warnings.append(
                f"Skipped supported {item.entity_type} {item.source_handle} on unmapped layer '{item.layer}'."
            )
            continue
        converted = _geometry_for(item, scale, warnings)
        if converted is None:
            continue
        geometry_kind, coordinates = converted
        if not geometry_compatible(element_type, geometry_kind):
            warnings.append(
                f"Skipped {item.entity_type} {item.source_handle} on layer '{item.layer}': "
                f"{geometry_kind} geometry is not compatible with mapped type '{element_type}'."
            )
            continue

        safe_handle = item.source_handle.replace("/", "-").replace(":", "-")
        base_id = f"DXF-{safe_handle}"
        identifiers[base_id] += 1
        element_id = (
            base_id
            if identifiers[base_id] == 1
            else f"{base_id}-{identifiers[base_id]}"
        )
        properties: dict[str, Any] = {"name": item.layer}
        if element_type == "door" and geometry_kind == "linestring":
            properties["width_m"] = sum(
                math.dist(start, end) for start, end in pairwise(coordinates)
            )
        elements.append(
            {
                "id": element_id,
                "type": element_type,
                "geometry": {"kind": geometry_kind, "coordinates": coordinates},
                "properties": properties,
                "source_ref": {
                    "format": "dxf",
                    "layer": item.layer,
                    "handle": item.source_handle,
                    "confidence": 1.0,
                },
            }
        )

    if not elements:
        raise DxfImportError(
            "No supported geometry was imported. Map at least one supported layer to a compatible layout element type."
        )
    if any(
        element["type"] == "corridor" and element["geometry"]["kind"] == "polygon"
        for element in elements
    ):
        warnings.append(
            "Review imported corridor shapes; non-rectangular corridors need properties.spine before clearance checking."
        )
    source_units_map = {1.0: "m", 0.001: "mm", 0.01: "cm", 0.3048: "ft", 0.0254: "in"}
    source_units = source_units_map.get(scale, "UNKNOWN")
    layout = LayoutDocument.model_validate(
        {
            "layout_version_id": f"dxf-{uuid.uuid4()}",
            "version_label": version_label,
            "units": "m",
            "source_units": source_units,
            "unit_resolution_status": "DECLARED"
            if unit_scale is None
            else "CONFIRMED_IN_PREFLIGHT",
            "transform": {
                "scale_factor_to_m": scale,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": 0.0,
                "is_mirrored": False,
            },
            "bounds": _bounds(elements),
            "elements": elements,
            "warnings": list(dict.fromkeys(warnings)),
        }
    )
    return layout, layout.warnings, scale
