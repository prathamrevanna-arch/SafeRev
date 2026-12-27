"""Offline v1 replay. Run from repo root with python -m backend.scripts.benchmark_conditional."""

import argparse
import csv
from pathlib import Path
from statistics import median

from backend.app.engine.conditional import SAFEREV_DEMO_ILLUSTRATIVE_V1 as PROFILE
from backend.app.engine.conditional import (
    Preview,
    field_key,
    fixture,
    joint_fixture,
    run,
)
from backend.app.engine.rules import assess_layout
from backend.app.engine.verifier import verify_proposal
from backend.app.models.layout import LayoutElement

BASELINES = ("single-plan", "assume-default", "ask-everything", "selective")
COLUMNS = [
    "case_id",
    "scenario",
    "baseline",
    "questions_asked",
    "recommended_move",
    "withheld_reason",
    "outcome_on_reveal",
]


def fixtures():
    """Ordered moves are preferences. Reveal tuples follow detail order."""
    detached = fixture()
    door = detached.plan.elements[5]
    door.properties.connects = None
    door.geometry.coordinates = [[6, 5], [7, 5]]
    yield "disconnected door", detached, ("right",)

    remote = fixture()
    route, cabinet = [remote.plan.elements[i].model_copy(deep=True) for i in (4, 6)]
    route.id = "RemoteRoute"
    route.geometry.coordinates = [[5, 5], [7, 5]]
    cabinet.id = "RemoteCabinet"
    cabinet.geometry.coordinates = [
        [[6, 4.8], [6.5, 4.8], [6.5, 5.2], [6, 5.2], [6, 4.8]]
    ]
    remote.plan.elements.extend([route, cabinet])
    yield "pre-existing remote defect", remote, ("left",)

    pair = joint_fixture()
    a, b, c = fixture().moves
    opposite = b.model_copy(update={"id": "Spot D", "dx": 3.4})
    yield (
        "opposing door swings",
        pair.model_copy(update={"moves": (b, opposite, a)}),
        ("left", "right"),
    )
    yield (
        "misleading attractive wrong move",
        fixture().model_copy(update={"moves": (b, a)}),
        ("left",),
    )
    yield "jointly decisive interacting unknowns", pair, ("right", "left")
    yield (
        "no robust candidate",
        fixture().model_copy(update={"moves": (b, c)}),
        ("left",),
    )


def single(req):
    def findings(plan, config):
        return assess_layout(plan, PROFILE).findings

    for m in req.moves:
        verdict = verify_proposal(
            req.plan,
            {
                "action": "move_element",
                "element_id": req.furniture_id,
                "dx": m.dx,
                "dy": m.dy,
                "angle_deg": m.angle_deg,
            },
            f"EXIT_OBSTRUCTION:{req.route_id}:{req.furniture_id}",
            PROFILE.rule_config,
            findings,
        )
        if verdict.status == "RESOLVED":
            return m.id
    return ""


def confirm(req, answers):
    def update(d):
        if field_key(d) not in answers:
            return d
        return d.model_copy(
            update={
                "confirmed": True,
                "allowed_values": (answers[field_key(d)],),
                "source": "replay",
            }
        )

    return req.model_copy(
        update={
            "detail": update(req.detail),
            "additional": tuple(map(update, req.additional)),
        }
    )


def checked(req):
    result = run(req)
    if any(c["status"] == "NOT_VERIFIED" for c in result["candidates"]):
        raise RuntimeError([c["reason"] for c in result["candidates"]])
    return result


def choose(req, truth, method):
    if method == "single-plan":
        return single(req), 0
    # Assume right-handed swings for all unresolved doors.
    answers = {}
    if method == "assume-default":
        answers = dict.fromkeys(truth, "right")
    if method == "ask-everything":
        answers = truth.copy()
    while True:
        report = checked(confirm(req, answers))
        move = next(
            (
                c["move"].id
                for c in report["candidates"]
                if c["status"] == "PASSES_ALL_TESTED"
            ),
            "",
        )
        key = report["next_field"]
        if move or not key:
            return move, 0 if method == "assume-default" else len(answers)
        answers[key] = truth[key]


def replay(path):
    rows = []
    for i, (scenario, source, reveal) in enumerate(fixtures(), 1):
        req = Preview.model_validate(source.model_dump())
        truth = dict(
            zip(map(field_key, (req.detail, *req.additional)), reveal, strict=True)
        )
        actual = {
            c["move"].id: c["status"] == "PASSES_ALL_TESTED"
            for c in checked(confirm(req, truth))["candidates"]
        }
        for method in BASELINES:
            move, n = choose(req, truth, method)
            outcome = "withheld" if not move else "correct" if actual[move] else "wrong"
            rows.append(
                (
                    f"v1-{i:02}",
                    scenario,
                    method,
                    n,
                    move,
                    "" if move else "No accepted move",
                    outcome,
                )
            )
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    print("baseline questions wrong withheld")
    for method in BASELINES:
        group = [r for r in rows if r[2] == method]
        print(
            method,
            sum(r[3] for r in group),
            sum(r[-1] == "wrong" for r in group),
            sum(r[-1] == "withheld" for r in group),
        )


def stress_fixtures():
    def add(req, name, x, y):
        door = req.plan.elements[5].model_copy(deep=True)
        door.id = name
        door.properties.connects = None
        door.properties.width_m = 0.75
        door.geometry.coordinates = [[x, y], [x + 0.75, y]]
        req.plan.elements.append(door)
        detail = req.detail.model_copy(update={"door_id": name})
        return req.model_copy(update={"additional": (*req.additional, detail)})

    remote = fixture()
    for i, x in enumerate([0.5, 3.5, 5.5], 3):
        remote = add(remote, f"D{i}", x, 5)
    yield "four doors with three distant", remote

    pair = joint_fixture()
    pair.plan.elements[-1].geometry.coordinates = [[4.85, 0], [5.85, 0]]
    yield "three doors with overlapping pair", add(pair, "D4", 1, 5)


def performance(path):
    scenarios = [(name, req) for name, req, _ in fixtures()] + list(stress_fixtures())
    rows = []
    for name, source in scenarios:
        req = Preview.model_validate(source.model_dump())
        reference = run(req, mode="exhaustive")
        reuse = run(req, mode="equivalence_reuse")
        metrics = [r.pop("compute") for r in (reference, reuse)]
        mismatches = sum(
            a != b
            for a, b in zip(reference["candidates"], reuse["candidates"], strict=True)
        )
        mismatches += sum(
            reference[k] != reuse[k] for k in reference if k != "candidates"
        )
        for info, report in zip(metrics, (reference, reuse), strict=True):
            if any(c["status"] == "NOT_VERIFIED" for c in report["candidates"]):
                raise RuntimeError(f"Incomplete benchmark: {name}")
            rows.append(dict(scenario=name, **info, mismatches=mismatches))
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if any(row["mismatches"] for row in rows):
        raise RuntimeError("Exhaustive comparison failed")


def office_floor():
    """Two wings opening onto a main hall, with a perpendicular exit branch."""
    req = joint_fixture()
    plan = req.plan
    plan.layout_version_id = "office-floor"
    plan.bounds = (-24, -9, 11, 6)
    plan.elements[1].geometry.coordinates = [
        [[-24, -3], [8, -3], [8, 0], [-24, 0], [-24, -3]]
    ]
    plan.elements[1].properties.spine = [(-24, -1.5), (8, -1.5)]
    extra = list(req.additional)

    def add(key, kind, shape, coords, **props):
        plan.elements.append(
            LayoutElement(
                id=key,
                type=kind,
                geometry={"kind": shape, "coordinates": coords},
                properties=props,
            )
        )

    add(
        "Branch",
        "corridor",
        "polygon",
        [[[8, -9], [11, -9], [11, 0], [8, 0], [8, -9]]],
        spine=[[9.5, -9], [9.5, 0]],
    )
    add("South", "exit", "point", [9.5, -9])
    add(
        "SouthDoor",
        "door",
        "linestring",
        [[9, -9], [10, -9]],
        hinge="start",
        swing_side="right",
        connects=["Branch", "South"],
    )
    for wing, y, n in [("North", 0, 6), ("South", -9, 8)]:
        edge = 0 if y == 0 else -3
        for i in range(n):
            x = -24 + 4 * i
            room = f"{wing}-{i}"
            add(
                room,
                "room",
                "polygon",
                [[[x, y], [x + 4, y], [x + 4, y + 6], [x, y + 6], [x, y]]],
            )
            add(
                room + "-entry",
                "door",
                "linestring",
                [[x + 1, edge], [x + 2, edge]],
                hinge="start",
                swing_side="left" if y == 0 else "right",
                connects=[room, "Hall"],
            )
            if i:
                key = room + "-link"
                unknown = i == 1
                add(
                    key,
                    "door",
                    "linestring",
                    [[x, y + 3], [x, y + 4]],
                    hinge="start",
                    swing_side=None if unknown else "left",
                    connects=None if unknown else [f"{wing}-{i - 1}", room],
                )
                if unknown:
                    extra.append(req.detail.model_copy(update={"door_id": key}))
    return Preview.model_validate({**req.model_dump(), "additional": extra})


def paired_office(pairs=5):
    req = office_floor()
    modes = ("exhaustive", "equivalence_reuse")
    samples = {m: [] for m in modes}
    for i in range(pairs):
        reports = []
        for mode in modes if i % 2 == 0 else modes[::-1]:
            result = run(req, mode=mode)
            samples[mode].append(result.pop("compute"))
            if any(
                c["status"] == "NOT_VERIFIED" or len(c["cases"]) != 16
                for c in result["candidates"]
            ):
                raise RuntimeError(result["candidates"][0]["reason"])
            reports.append(result)
        if reports[0] != reports[1]:
            raise RuntimeError(f"Office mismatch in pair {i + 1}")
    return {
        m: {
            k: median(r[k] for r in rows)
            for k in ("runtime_ms", "whole_checks", "reused_checks", "overhead_ms")
        }
        for m, rows in samples.items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("conditional-v1.csv"))
    parser.add_argument("--perf-output", type=Path)
    parser.add_argument(
        "--office", action="store_true", help="Run five paired office trials only"
    )
    args = parser.parse_args()
    if args.office:
        print("5 pairs, 30 doors, 16 cases", paired_office(), "0 mismatches")
        raise SystemExit
    if args.perf_output and args.output.resolve() == args.perf_output.resolve():
        parser.error("Use separate output files")
    replay(args.output)
    if args.perf_output:
        performance(args.perf_output)
