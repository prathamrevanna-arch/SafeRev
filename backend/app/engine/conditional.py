"""Bounded uncertain doors, ranked translations and a request-local assessment scope."""

import hashlib
import json
import subprocess
import sys
from itertools import combinations, product
from math import hypot, prod
from pathlib import Path
from time import monotonic, perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from shapely.affinity import rotate, translate
from shapely.errors import GEOSException

from backend.app.models.layout import LayoutDocument, LayoutElement

from .applier import _validate_movable_candidate, door_sweep, stations, turn
from .egress import EgressRequest, audit_doors, door_sector
from .geometry import from_shapely, physical_shape, to_shapely, validate_geometry
from .navigation import NavigationCache
from .profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from .rules import assess_layout
from .verifier import evaluate_assessment_verification, preserve_r07_target_pair

Side = Literal["left", "right"]


class Frozen(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, str_strip_whitespace=True
    )


class DoorField(Frozen):
    door_id: str = Field(min_length=1)
    allowed_values: tuple[str, ...] = Field(min_length=1, max_length=2)
    source: str = Field(min_length=1, max_length=120)
    confirmed: StrictBool

    @model_validator(mode="after")
    def cases(self):
        if len(set(self.allowed_values)) != (1 if self.confirmed else 2) or len(
            set(self.allowed_values)
        ) != len(self.allowed_values):
            raise ValueError("Provide both values once, or one confirmed answer.")
        return self


class Detail(DoorField):
    field: Literal["swing_side"]
    allowed_values: tuple[Side, ...] = Field(min_length=1, max_length=2)


class Hinge(DoorField):
    field: Literal["hinge"]
    allowed_values: tuple[Literal["start", "end"], ...] = Field(
        min_length=1, max_length=2
    )


class Move(Frozen):
    id: str = Field(min_length=1, max_length=64)
    dx: float = Field(ge=-100, le=100)
    dy: float = Field(ge=-100, le=100)
    angle_deg: Literal[0, 90, 180, 270] = 0

    @model_validator(mode="after")
    def displacement(self):
        if hypot(self.dx, self.dy) < 1e-4:
            raise ValueError("A furniture move must change position.")
        return self


class Preview(Frozen):
    plan: LayoutDocument
    detail: Detail
    additional: tuple[Detail | Hinge, ...] = ()
    furniture_id: str
    route_id: str
    moves: tuple[Move, ...] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def references(self):
        if len({m.id for m in self.moves}) != len(self.moves) or len(
            {(m.dx, m.dy, m.angle_deg) for m in self.moves}
        ) != len(self.moves):
            raise ValueError("Provide unique move IDs and translations.")
        ids = {e.id: e for e in self.plan.elements}
        for key, kind in [
            (self.furniture_id, "furniture"),
            (self.route_id, "exit_route"),
            (self.detail.door_id, "door"),
        ]:
            if key not in ids or ids[key].type != kind or ":" in key:
                raise ValueError(f"Expected a {kind} ID")
        if not ids[self.furniture_id].properties.movable:
            raise ValueError("Select movable furniture.")
        seen = set()
        for d in (self.detail, *self.additional):
            if (
                d.door_id not in ids
                or ids[d.door_id].type != "door"
                or ":" in d.door_id
                or (d.door_id, d.field) in seen
            ):
                raise ValueError("Expected unique door fields")
            seen.add((d.door_id, d.field))
            known = getattr(ids[d.door_id].properties, d.field)
            if known and (known,) != d.allowed_values:
                raise ValueError("Conflicting drawing and door detail.")
        return self


def fixture(answer: Side | None = None):
    def element(key, kind, shape, coords, **props):
        return {
            "id": key,
            "type": kind,
            "geometry": {"kind": shape, "coordinates": coords},
            "properties": props,
            "source_ref": {},
        }

    plan = LayoutDocument(
        layout_version_id="conditional-example",
        version_label="A",
        units="m",
        source_units="m",
        unit_resolution_status="DECLARED",
        transform={
            "scale_factor_to_m": 1,
            "origin_offset_m": (0, 0),
            "rotation_deg": 0,
            "is_mirrored": False,
        },
        bounds=(0, -3, 8, 6),
        warnings=[],
        elements=[
            element(
                "Room",
                "room",
                "polygon",
                [[[0, 0], [8, 0], [8, 6], [0, 6], [0, 0]]],
                occupiable=True,
            ),
            element(
                "Hall",
                "corridor",
                "polygon",
                [[[0, -3], [8, -3], [8, 0], [0, 0], [0, -3]]],
                spine=[[0, -1.5], [8, -1.5]],
            ),
            element(
                "D1",
                "door",
                "linestring",
                [[8, 2.5], [8, 3.5]],
                hinge="start",
                swing_side="left",
                connects=["Room", "Exit"],
            ),
            element("Exit", "exit", "point", [8, 3]),
            element("Route", "exit_route", "linestring", [[1, 3], [8, 3]]),
            element(
                "D2",
                "door",
                "linestring",
                [[4, 0], [5, 0]],
                hinge="start",
                width_m=1,
                connects=["Room", "Hall"],
            ),
            element(
                "Cabinet",
                "furniture",
                "polygon",
                [[[2, 2.8], [2.5, 2.8], [2.5, 3.2], [2, 3.2], [2, 2.8]]],
                movable=True,
            ),
        ],
    )
    return Preview(
        plan=plan,
        detail=Detail(
            door_id="D2",
            field="swing_side",
            allowed_values=(answer,) if answer else ("left", "right"),
            source="reviewer" if answer else "example",
            confirmed=answer is not None,
        ),
        furniture_id="Cabinet",
        route_id="Route",
        moves=(
            Move(id="Spot A", dx=0, dy=1.5),
            Move(id="Spot B", dx=2.1, dy=-2.6),
            Move(id="Spot C", dx=1, dy=0),
        ),
    )


def rule_ids(plan, profile):
    ids = list(profile.enabled_rule_ids)
    if plan.study is not None:
        ids.extend(["R05", "R06"])
        if plan.study.extinguishers is not None:
            ids.append("EXT")
        if plan.study.heads is not None:
            ids.append("HEADS")
    return ids


def inspect(plan, profile):
    cache = NavigationCache()
    assessment = assess_layout(plan, profile, navigation=cache)
    doors = audit_doors(EgressRequest(plan=plan, mode="doors"), cache.get(plan))[
        "doors"
    ]
    for door in doors:
        if door.get("unknown") or door.get("missing_spine"):
            raise ValueError(
                f"Check {door['id']} hinge, swing geometry or corridor spine."
            )
    if [r.rule_id for r in assessment.rule_evaluations] != rule_ids(plan, profile):
        raise ValueError("Incomplete rule coverage")
    for rule in assessment.rule_evaluations:
        if rule.status in ("INDETERMINATE", "NOT_EVALUATED") or any(
            s.status in ("INDETERMINATE", "NOT_EVALUATED") for s in rule.subject_results
        ):
            raise ValueError(f"{rule.rule_id} incomplete")
    return assessment, {d["id"]: d for d in doors}, cache.get(plan)


Mode = Literal["exhaustive", "equivalence_reuse"]


class Compute(Frozen):
    mode: Mode
    whole_checks: int
    reused_checks: int
    overhead_ms: float
    runtime_ms: float


def inspection_key(plan):
    """Exact request-local projection for inspect only, never a move verdict.

    Without study, rules and navigation use closed leaves. Only audit_doors
    reads hinge/side. A disconnected sector disjoint from all blockers,
    corridors and other sweeps has empty hits and pinches for either value.
    No arc, inward flag or navigation object from it is exposed as evidence.
    Keep every other input (including element order and moved footprint)
    verbatim. No coordinate rounding, proximity heuristic or digest equality.
    """
    if plan.study is not None or not any(
        e.type == "door" and not e.properties.connects for e in plan.elements
    ):
        return None
    zones = {}
    regions = {}
    for e in plan.elements:
        if e.type == "room":
            continue
        shape = physical_shape(e)
        if shape.is_empty or not shape.is_valid:
            return None
        if e.type == "door":
            sweep = door_sweep(e)
            if sweep is None or len(e.geometry.coordinates) != 2 or shape.length < 0.01:
                return None
            sector = door_sector(e)[2]
            if not sector.is_valid or not sweep.is_valid or not sweep.covers(sector):
                return None
            if any(sweep.intersects(other) for other in zones.values()):
                return None
            zones[e.id] = sweep
        elif e.type in {
            "corridor",
            "wall",
            "equipment",
            "exit",
            "exit_route",
            "furniture",
        }:
            if e.type == "exit" and shape.geom_type != "Point":
                return None
            regions[e.id] = shape
        else:
            return None
    if any(
        sum(zone.intersects(regions[e.id]) for zone in zones.values()) > 1
        for e in plan.elements
        if e.type == "corridor"
    ):
        return None
    data = plan.model_dump(mode="json")
    projected = False
    for e, entry in zip(plan.elements, data["elements"], strict=True):
        if e.type != "door" or e.properties.connects:
            continue
        if all(zones[e.id].disjoint(region) for region in regions.values()):
            entry["properties"].pop("hinge", None)
            entry["properties"].pop("swing_side", None)
            projected = True
    return json.dumps(data, sort_keys=True, allow_nan=False) if projected else None


class Inspections:
    def __init__(self, mode, profile):
        self.mode = mode
        self.profile = profile
        self.cache = {}
        self.executed = self.hits = 0
        self.overhead = 0.0

    def __call__(self, plan):
        key = None
        if self.mode == "equivalence_reuse":
            start = perf_counter()
            try:
                key = inspection_key(plan)
                if key is not None and key in self.cache:
                    self.hits += 1
                    return self.cache[key]
            except (ValueError, GEOSException, ArithmeticError, TypeError):
                key = None
            finally:
                self.overhead += perf_counter() - start
        self.executed += 1
        result = inspect(plan, self.profile)
        if key is not None:
            start = perf_counter()
            self.cache[key] = result
            self.overhead += perf_counter() - start
        return result


def compare(req, plan, move, profile, baseline, inspections):
    before, old, source_nav = baseline
    key = f"EXIT_OBSTRUCTION:{req.route_id}:{req.furniture_id}"
    if not any(f.finding_key == key and f.status == "FAIL" for f in before.findings):
        raise ValueError(f"No initial failure for {key}")
    candidate = plan.model_copy(deep=True)
    item = next(e for e in candidate.elements if e.id == req.furniture_id)
    shape = to_shapely(item.geometry)
    if move.angle_deg:
        shape = rotate(shape, move.angle_deg, origin="centroid")
        item.properties.front_face = turn(item.properties.front_face, move.angle_deg)
    shape = translate(shape, move.dx, move.dy)
    collision = _validate_movable_candidate(
        plan, item.id, item.type, item.properties.movable, shape
    )
    item.geometry = from_shapely(shape)
    candidate, _ = validate_geometry(candidate, profile.geometry_config)
    after, new, candidate_nav = inspections(candidate)
    after = preserve_r07_target_pair(key, candidate, before, after, profile)
    verdict = evaluate_assessment_verification(key, before, after)
    if verdict.status == "INDETERMINATE":
        raise ValueError(verdict.summary)
    reasons = []
    if verdict.status != "RESOLVED":
        reasons.append(verdict.summary)
    for index, xy in enumerate(stations(plan), 1):
        if source_nav.station_access(xy) - candidate_nav.station_access(xy):
            reasons.append(f"This change cuts off access to extinguisher {index}.")
    if collision:
        reasons.append(collision)
    for door, row in new.items():
        for hit in sorted(set(row["hits"]) - set(old[door]["hits"])):
            reasons.append(f"{door} swing intersects {hit}")
        widths = {p["id"]: p["remaining"] for p in old[door]["pinches"]}
        for cut in row["pinches"]:
            if cut["remaining"] < widths.get(cut["id"], float("inf")):
                reasons.append(
                    f"{door} reduces {cut['id']} to {cut['remaining']:.2f} m"
                )

    def evidence(result, rows):
        return {
            "failed": sorted(
                f.finding_key for f in result.findings if f.status == "FAIL"
            ),
            "doors": [
                {"id": d["id"], "hits": d["hits"], "pinches": d["pinches"]}
                for d in rows.values()
            ],
        }

    return {
        "moved": item,
        "passed": not reasons,
        "reasons": reasons,
        "before": evidence(before, old),
        "after": evidence(after, new),
    }


MAX_CASES = 16
MAX_SECONDS = 10


def fingerprint(req, profile=None):
    profile = profile or SAFEREV_DEMO_ILLUSTRATIVE_V1
    payload = [req.model_dump(mode="json"), profile.model_dump(mode="json")]
    return (
        "v2-"
        + hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


def field_key(d):
    return f"{d.door_id}:{d.field}"


def select(results):
    """Count single-axis pass/fail edges across moves. Tie-break by field ID.
    Multiple influential axes mean the outcome cannot be decided by one field alone.
    """
    scores = {}
    for row in results:
        if row["status"] != "DEPENDS_ON_ANSWER":
            continue
        edges = {}
        cases = row["cases"]
        for i, j in combinations(range(len(cases)), 2):
            a, b = cases[i], cases[j]
            if a["passed"] == b["passed"]:
                continue
            diff = [k for k, v in a["answers"].items() if b["answers"][k] != v]
            if len(diff) == 1:
                key = diff[0]
                scores[key] = scores.get(key, 0) + 1
                edges.setdefault(key, (i, j) if a["passed"] else (j, i))
        if len(edges) > 1:
            row["interacting"] = sorted(edges)
        row["contrasts"] = edges
    return min(scores, key=lambda k: (-scores[k], k), default=None)


def run(
    request: Preview,
    *,
    seconds=MAX_SECONDS,
    expected=None,
    failure=None,
    mode: Mode = "equivalence_reuse",
):
    start = perf_counter()
    inspections = Inspections(mode, SAFEREV_DEMO_ILLUSTRATIVE_V1.model_copy(deep=True))
    report = _evaluate(request, inspections, seconds, expected, failure)
    report["compute"] = Compute(
        mode=mode,
        whole_checks=inspections.executed,
        reused_checks=inspections.hits,
        overhead_ms=1000 * inspections.overhead,
        runtime_ms=1000 * (perf_counter() - start),
    ).model_dump()
    return report


def _evaluate(request, inspections, seconds, expected, failure):
    deadline = monotonic() + min(seconds, MAX_SECONDS)
    req = request.model_copy(deep=True)
    profile = inspections.profile
    version = fingerprint(req, profile)
    details = (req.detail, *req.additional)
    total = prod(len(d.allowed_values) for d in details)
    results = [
        {
            "move": m,
            "cases": [],
            "status": "NOT_VERIFIED",
            "reason": None,
            "interacting": [],
            "contrasts": {},
        }
        for m in req.moves
    ]
    report = {
        "request": req,
        "profile_id": profile.profile_version_id,
        "fingerprint": version,
        "checks": [
            *rule_ids(req.plan, profile),
            "Placement",
            "Door sweep and corridor pinch",
        ],
        "candidates": results,
        "question": None,
        "next_field": None,
        "stale": expected is not None and expected != version,
    }

    def stop(reason):
        for row in results:
            row.update(status="NOT_VERIFIED", reason=reason)
        return report

    if report["stale"]:
        return stop("Stale evidence. Verify the current inputs again.")
    if failure:
        return stop(failure)
    if total > MAX_CASES:
        return stop(f"Completion limit exceeded ({MAX_CASES})")

    def budget():
        if monotonic() >= deadline:
            raise TimeoutError("Preview time limit reached")

    try:
        budget()
        for values in product(*(d.allowed_values for d in details)):
            budget()
            plan, _ = validate_geometry(
                req.plan.model_copy(deep=True), profile.geometry_config
            )
            doors = {e.id: e for e in plan.elements if e.type == "door"}
            answers = {}
            for d, value in zip(details, values, strict=True):
                setattr(doors[d.door_id].properties, d.field, value)
                answers[field_key(d)] = value
            for door in doors.values():
                if door.properties.ifc_door_operation_issue:
                    return stop(
                        f"Unsupported or conflicting IFC door operation: {door.id}"
                    )
                if not door.properties.hinge or not door.properties.swing_side:
                    return stop(f"Unresolved hinge or swing for {door.id}")
            budget()
            baseline = inspections(plan)
            for row in results:
                budget()
                try:
                    case = compare(
                        req, plan, row["move"], profile, baseline, inspections
                    )
                    row["cases"].append(
                        dict(answers=answers, swing_side=values[0], **case)
                    )
                except (ValueError, GEOSException) as exc:
                    row["reason"] = str(exc) or "Incomplete evaluation"
                budget()
    except (ValueError, GEOSException, TimeoutError) as exc:
        return stop(str(exc) or "Incomplete evaluation")
    for row in results:
        cases = row["cases"]
        if len(cases) != total:
            continue
        count = sum(c["passed"] for c in cases)
        if count == total:
            row["status"] = "PASSES_ALL_TESTED"
        elif count:
            row["status"] = "DEPENDS_ON_ANSWER"
        else:
            row.update(status="REJECTED", reason=cases[0]["reasons"][0])
    key = select(results)
    if key:
        report.update(next_field=key, question=f"Check Door {key.split(':')[0]} first")
    return report


def joint_fixture():
    req = fixture()
    door = req.plan.elements[5].model_copy(deep=True)
    door.id = "D3"
    door.geometry.coordinates = [[5, 0], [6, 0]]
    door.properties.hinge = "end"
    req.plan.elements.append(door)
    return req.model_copy(
        update={
            "additional": (req.detail.model_copy(update={"door_id": "D3"}),),
            "moves": (req.moves[1].model_copy(update={"dx": 2.75}),),
        }
    )


class Example(Frozen):
    example: Literal["D2", "joint"]
    answer: Side | None = None


class Pinch(Frozen):
    id: str
    original: float
    remaining: float
    point: tuple[float, float]


class Door(Frozen):
    id: str
    hits: list[str]
    pinches: list[Pinch]


class Evidence(Frozen):
    failed: list[str]
    doors: list[Door]


class Case(Frozen):
    answers: dict[str, str]
    moved: LayoutElement
    swing_side: Side
    passed: bool
    reasons: list[str]
    before: Evidence
    after: Evidence


class Candidate(Frozen):
    interacting: list[str]
    contrasts: dict[str, tuple[int, int]]
    move: Move
    status: Literal[
        "PASSES_ALL_TESTED", "DEPENDS_ON_ANSWER", "REJECTED", "NOT_VERIFIED"
    ]
    reason: str | None
    cases: list[Case]


class Report(Frozen):
    compute: Compute
    fingerprint: str
    stale: bool
    next_field: str | None
    request: Preview
    profile_id: str
    checks: list[str]
    candidates: list[Candidate]
    question: str | None


def bounded_preview(req, expected=None):
    """Enforce wall time even during a blocking native geometry call."""
    if expected is not None and fingerprint(req) != expected:
        return Report.model_validate(run(req, expected=expected))
    try:
        worker = subprocess.run(
            [sys.executable, "-m", "backend.app.engine.conditional_worker"],
            cwd=Path(__file__).resolve().parents[3],
            input=req.model_dump_json().encode(),
            stdout=subprocess.PIPE,
            timeout=MAX_SECONDS,
            check=True,
        )
        return Report.model_validate_json(worker.stdout)
    except subprocess.TimeoutExpired:
        reason = "Preview time limit reached"
    except (ValueError, OSError, subprocess.CalledProcessError):
        reason = "Preview worker unavailable or incomplete"
    return Report.model_validate(run(req, failure=reason))
