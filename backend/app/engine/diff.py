from __future__ import annotations

import itertools
from dataclasses import dataclass

from shapely.geometry.base import BaseGeometry

from backend.app.engine.geometry import to_shapely, validate_geometry
from backend.app.models.diff import DiffEntry, RevisionDiff
from backend.app.models.layout import LayoutDocument, LayoutElement

UNCHANGED_TOLERANCE_M = 0.01
SPATIAL_RADIUS_M = 2.0
ACCEPT_SCORE = 0.75
UNCERTAIN_SCORE = 0.45


@dataclass(frozen=True)
class _Item:
    element: LayoutElement
    geometry: BaseGeometry


def _items(layout: LayoutDocument) -> list[_Item]:
    return [_Item(e, to_shapely(e.geometry)) for e in layout.elements]


def _hausdorff(a: BaseGeometry, b: BaseGeometry) -> float:
    return float(a.hausdorff_distance(b))


def _relative_size_change(a: BaseGeometry, b: BaseGeometry) -> float:
    measure_a = a.area if a.area > 0 else a.length
    measure_b = b.area if b.area > 0 else b.length
    if measure_a == 0 and measure_b == 0:
        return 0.0
    return abs(measure_a - measure_b) / measure_a


def _classify_pair(
    a: _Item, b: _Item, confidence: float, matched_by: str, tolerance: float
) -> DiffEntry:
    delta = _hausdorff(a.geometry, b.geometry)
    size_change = _relative_size_change(a.geometry, b.geometry)
    properties_changed = a.element.properties.model_dump(
        mode="json"
    ) != b.element.properties.model_dump(mode="json")
    if (
        a.element.type == b.element.type
        and a.element.geometry.kind == b.element.geometry.kind
        and delta <= tolerance
        and not properties_changed
    ):
        status, reason = (
            "UNCHANGED",
            f"Matched by {matched_by}; geometry differs by at most {tolerance:.2f} m.",
        )
    elif properties_changed and delta <= tolerance and a.element.type == b.element.type:
        status, reason = (
            "MODIFIED",
            f"Matched by {matched_by}; mapped properties changed.",
        )
    elif (
        a.element.type == b.element.type
        and a.element.geometry.kind == b.element.geometry.kind
        and size_change < 0.05
    ):
        status, reason = (
            "RELOCATED",
            f"Matched by {matched_by}; position changed while area/length changed by less than 5%.",
        )
    else:
        status, reason = (
            "MODIFIED",
            f"Matched by {matched_by}; geometry, type, or size changed materially.",
        )
    return DiffEntry(
        status=status,
        before_element_id=a.element.id,
        after_element_id=b.element.id,
        element_type=b.element.type,
        confidence=confidence,
        reason=reason,
    )


def _handle(item: _Item) -> str | None:
    return item.element.source_ref.handle


def _spatial_similarity(a: _Item, b: _Item) -> tuple[float, float]:
    distance = float(a.geometry.centroid.distance(b.geometry.centroid))
    if distance > SPATIAL_RADIUS_M:
        return distance, 0.0
    # Buffering points/lines by the declared geometry precision gives them a
    # comparable overlap score; polygons use their actual footprints.
    ga = a.geometry if a.geometry.area > 0 else a.geometry.buffer(0.005)
    gb = b.geometry if b.geometry.area > 0 else b.geometry.buffer(0.005)
    union_area = ga.union(gb).area
    iou = ga.intersection(gb).area / union_area if union_area else 0.0
    score = 0.5 * max(0.0, 1.0 - distance / SPATIAL_RADIUS_M) + 0.5 * iou
    return distance, score


def compare_revisions(
    layout_a: LayoutDocument,
    layout_b: LayoutDocument,
    tolerance: float = UNCHANGED_TOLERANCE_M,
) -> RevisionDiff:
    """Compare immutable layouts by IDs, CAD handles, then cautious spatial fallback."""
    a, _ = validate_geometry(layout_a)
    b, _ = validate_geometry(layout_b)
    before, after = _items(a), _items(b)
    used_a: set[int] = set()
    used_b: set[int] = set()
    entries: list[DiffEntry] = []
    by_a = {item.element.id: i for i, item in enumerate(before)}
    by_b = {item.element.id: i for i, item in enumerate(after)}

    # Pass one: stable IDs take precedence, even when the type changed.
    for element_id in sorted(by_a.keys() & by_b.keys()):
        i, j = by_a[element_id], by_b[element_id]
        entries.append(_classify_pair(before[i], after[j], 1.0, "stable ID", tolerance))
        used_a.add(i)
        used_b.add(j)

    # Then match CAD handles, but only when both handle and type agree.
    handle_index: dict[tuple[str, str], list[int]] = {}
    for j, item in enumerate(after):
        handle = _handle(item)
        if j not in used_b and handle:
            handle_index.setdefault((item.element.type, handle), []).append(j)
    for i, item in enumerate(before):
        handle = _handle(item)
        if i in used_a or not handle:
            continue
        candidates = handle_index.get((item.element.type, handle), [])
        if len(candidates) == 1:
            j = candidates[0]
            entries.append(
                _classify_pair(item, after[j], 1.0, "source handle and type", tolerance)
            )
            used_a.add(i)
            used_b.add(j)
        elif len(candidates) > 1:
            candidate_ids = sorted(after[j].element.id for j in candidates)
            entries.append(
                DiffEntry(
                    status="UNCERTAIN",
                    before_element_id=item.element.id,
                    element_type=item.element.type,
                    confidence=1.0,
                    reason="The same source handle and type appears more than once in Version B.",
                    candidate_ids=candidate_ids,
                )
            )
            used_a.add(i)
            used_b.update(candidates)

    # Pass two: spatial fallback. Ambiguous candidates are reported, never guessed.
    for i, item in enumerate(before):
        if i in used_a:
            continue
        candidates = []
        for j, other in enumerate(after):
            if j in used_b or item.element.type != other.element.type:
                continue
            distance, score = _spatial_similarity(item, other)
            if distance <= SPATIAL_RADIUS_M and score >= UNCERTAIN_SCORE:
                candidates.append((score, other.element.id, j))
        candidates.sort(key=lambda c: (-c[0], c[1]))
        if not candidates:
            continue
        best_score = candidates[0][0]
        tied = [c for c in candidates if abs(c[0] - best_score) <= 1e-9]
        if best_score >= ACCEPT_SCORE and len(tied) == 1:
            _, _, j = tied[0]
            entries.append(
                _classify_pair(
                    item, after[j], best_score, "spatial similarity", tolerance
                )
            )
            used_a.add(i)
            used_b.add(j)
        else:
            possible = [c for c in candidates if c[0] >= UNCERTAIN_SCORE]
            ids = sorted({c[1] for c in possible})
            entries.append(
                DiffEntry(
                    status="UNCERTAIN",
                    before_element_id=item.element.id,
                    after_element_id=None,
                    element_type=item.element.type,
                    confidence=best_score,
                    reason="Spatial candidates are too similar to distinguish safely."
                    if len(tied) > 1
                    else "Spatial similarity is below the automatic-match threshold.",
                    candidate_ids=ids,
                )
            )
            used_a.add(i)
            used_b.update(c[2] for c in possible)

    uncertain_b = set()
    # Distant geometry alone cannot prove identity. Preserve ambiguity for review.
    for i, item in enumerate(before):
        if i in used_a or item.geometry.area <= 0:
            continue
        footprint = item.geometry.minimum_rotated_rectangle
        candidates = []
        for j, other in enumerate(after):
            if (
                j in used_b
                or item.element.type != other.element.type
                or other.geometry.area <= 0
            ):
                continue
            if (
                item.geometry.centroid.distance(other.geometry.centroid)
                <= SPATIAL_RADIUS_M
            ):
                continue
            if _relative_size_change(item.geometry, other.geometry) > 0.05:
                continue

            def aspect(rect):
                x = list(rect.exterior.coords)
                lengths = [
                    ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                    for a, b in itertools.pairwise(x)
                ]
                return max(lengths) / max(min(lengths), 1e-9)

            if (
                abs(
                    aspect(other.geometry.minimum_rotated_rectangle) / aspect(footprint)
                    - 1
                )
                <= 0.05
            ):
                candidates.append(other.element.id)
                uncertain_b.add(j)
        if candidates:
            entries.append(
                DiffEntry(
                    status="UNCERTAIN",
                    before_element_id=item.element.id,
                    element_type=item.element.type,
                    confidence=0.4,
                    reason="Possible long move. Confirm identity against "
                    + ", ".join(candidates),
                    candidate_ids=candidates,
                )
            )
            used_a.add(i)
    used_b.update(uncertain_b)
    for i, item in enumerate(before):
        if i not in used_a:
            entries.append(
                DiffEntry(
                    status="REMOVED",
                    before_element_id=item.element.id,
                    element_type=item.element.type,
                    confidence=1.0,
                    reason="No matching element was found in Version B.",
                )
            )
    for j, item in enumerate(after):
        if j not in used_b:
            entries.append(
                DiffEntry(
                    status="ADDED",
                    after_element_id=item.element.id,
                    element_type=item.element.type,
                    confidence=1.0,
                    reason="No matching element was found in Version A.",
                )
            )
    entries.sort(
        key=lambda e: (
            e.status,
            e.before_element_id or "",
            e.after_element_id or "",
            e.candidate_ids,
        )
    )
    return RevisionDiff(
        layout_a_version_id=a.layout_version_id,
        layout_b_version_id=b.layout_version_id,
        changes=entries,
    )
