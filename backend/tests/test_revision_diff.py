from __future__ import annotations

from pathlib import Path

from backend.app.engine.diff import compare_revisions
from backend.app.models.layout import LayoutDocument

ROOT = Path(__file__).resolve().parents[2]


def _layout(label: str, elements: list[dict]) -> LayoutDocument:
    return LayoutDocument.model_validate(
        {
            "layout_version_id": f"test-{label}",
            "version_label": label,
            "units": "m",
            "source_units": "m",
            "unit_resolution_status": "DECLARED",
            "transform": {
                "scale_factor_to_m": 1.0,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": 0.0,
                "is_mirrored": False,
            },
            "bounds": [-10, -10, 20, 20],
            "elements": elements,
            "warnings": [],
        }
    )


def _box(
    element_id: str, x: float, *, width: float = 1, handle: str | None = None
) -> dict:
    result = {
        "id": element_id,
        "type": "furniture",
        "geometry": {
            "kind": "polygon",
            "coordinates": [[[x, 0], [x + width, 0], [x + width, 1], [x, 1], [x, 0]]],
        },
        "properties": {},
    }
    if handle:
        result["source_ref"] = {"format": "dxf", "handle": handle, "confidence": 1.0}
    return result


def test_c03_cabinet_is_detected_as_modified():
    a = LayoutDocument.model_validate_json(
        (ROOT / "fixtures/layouts/c03_vA.json").read_text(encoding="utf-8-sig")
    )
    b = LayoutDocument.model_validate_json(
        (ROOT / "fixtures/layouts/c03_vB.json").read_text(encoding="utf-8-sig")
    )
    diff = compare_revisions(a, b)
    cabinet = next(
        change for change in diff.changes if change.before_element_id == "FURN-012"
    )
    assert cabinet.status == "MODIFIED"
    assert cabinet.after_element_id == "FURN-012"


def test_stable_id_matches_unchanged_relocated_and_modified():
    a = _layout("A", [_box("same", 0), _box("move", 2), _box("modify", 4)])
    b = _layout("B", [_box("same", 0), _box("move", 2.1), _box("modify", 4, width=2)])
    changes = {
        change.before_element_id: change.status
        for change in compare_revisions(a, b).changes
    }
    assert changes == {"same": "UNCHANGED", "move": "RELOCATED", "modify": "MODIFIED"}


def test_distant_shape_needs_confirmation():
    diff = compare_revisions(
        _layout("A", [_box("old", 0)]), _layout("B", [_box("new", 10)])
    )
    assert {
        (c.status, c.before_element_id, c.after_element_id) for c in diff.changes
    } == {("UNCERTAIN", "old", None)}
    assert diff.changes[0].candidate_ids == ["new"]


def test_handle_match_requires_same_type():
    before = _box("old-id", 0, handle="A1")
    after = _box("new-id", 1, handle="A1")
    change = compare_revisions(_layout("A", [before]), _layout("B", [after])).changes[0]
    assert change.status == "RELOCATED"
    assert change.before_element_id == "old-id" and change.after_element_id == "new-id"


def test_spatial_fallback_reports_tied_candidates_as_uncertain():
    before = _layout("A", [_box("old", 0)])
    after = _layout("B", [_box("candidate-a", 0), _box("candidate-b", 0)])
    changes = compare_revisions(before, after).changes
    uncertain = next(c for c in changes if c.status == "UNCERTAIN")
    assert uncertain.candidate_ids == ["candidate-a", "candidate-b"]


def test_distinct_ids_beyond_radius_require_review():
    diff = compare_revisions(
        _layout("A", [_box("old", 0)]), _layout("B", [_box("new", 8)])
    )
    assert {c.status for c in diff.changes} == {"UNCERTAIN"}
    assert next(e for e in diff.changes if e.status == "UNCERTAIN").candidate_ids == [
        "new"
    ]
