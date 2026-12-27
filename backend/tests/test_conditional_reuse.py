"""Exhaustive differential oracle. Only compute telemetry may differ."""

import pytest

from backend.app.engine import conditional as engine
from backend.app.models.layout import Study
from backend.scripts.benchmark_conditional import confirm, fixtures, stress_fixtures


def equivalent(req, **options):
    snapshot = req.model_dump_json()
    reference = engine.run(req, mode="exhaustive", **options)
    actual = engine.run(req, mode="equivalence_reuse", **options)
    assert snapshot == req.model_dump_json()
    first, second = (r.pop("compute") for r in (reference, actual))
    assert first["reused_checks"] == first["overhead_ms"] == 0
    assert first["whole_checks"] == second["whole_checks"] + second["reused_checks"]
    assert 0 <= second["overhead_ms"] <= second["runtime_ms"]
    # Includes ordered answers, before/after, every pass bit, selected question,
    # contrast indices, interacting fields, stale state and fingerprint.
    assert reference == actual
    assert actual["fingerprint"] == engine.fingerprint(req)
    return actual, second


@pytest.mark.parametrize(
    "name,req", [(n, r) for n, r, _ in fixtures()] + list(stress_fixtures())
)
def test_all_replays(name, req):
    report, counts = equivalent(req)
    total = 2 ** (1 + len(req.additional))
    for candidate in report["candidates"]:
        assert len(candidate["cases"]) == total
        assert candidate["status"] != "NOT_VERIFIED"
    expected = {"disconnected door": 4, "four doors with three distant": 56}
    assert counts["reused_checks"] == expected.get(name, 0)


def test_overlap_is_exhaustive_even_with_irrelevant_door(monkeypatch):
    req = list(stress_fixtures())[1][1]
    original = engine.inspect
    calls = []

    def observe(plan, profile):
        calls.append(plan)
        return original(plan, profile)

    monkeypatch.setattr(engine, "inspect", observe)
    report = engine.run(req, mode="equivalence_reuse")
    assert len(calls) == report["compute"]["whole_checks"] == 16
    assert report["compute"]["reused_checks"] == 0
    cases = report["candidates"][0]["cases"]
    assert {
        "D3" in d["hits"]
        for c in cases
        for d in c["before"]["doors"]
        if d["id"] == "D2"
    } == {True, False}


def test_baseline_isolated_but_move_enters_sweep():
    req = next(fixtures())[1]
    move = engine.Move(id="Near", dx=4.1, dy=2.4)
    report, counts = equivalent(req.model_copy(update={"moves": (move,)}))
    assert counts["reused_checks"] == 1
    assert counts["whole_checks"] == 3
    assert report["candidates"][0]["status"] == "DEPENDS_ON_ANSWER"


def test_prior_examples_and_changes():
    req = engine.fixture()
    report, _ = equivalent(req)
    assert [r["status"] for r in report["candidates"]] == [
        "PASSES_ALL_TESTED",
        "DEPENDS_ON_ANSWER",
        "REJECTED",
    ]
    for side in ("right", "left"):
        equivalent(engine.fixture(side))
        equivalent(confirm(engine.joint_fixture(), {"D2:swing_side": side}))
        stale, counts = equivalent(engine.fixture(side), expected=report["fingerprint"])
        assert stale["stale"] and not counts["whole_checks"]
    equivalent(
        req.model_copy(
            update={"moves": (req.moves[0].model_copy(update={"angle_deg": 90}),)}
        )
    )
    route = req.plan.elements[4].model_copy(deep=True)
    route.id = "Other"
    route.geometry.coordinates = [[1, 4.5], [6, 4.5]]
    req.plan.elements.append(route)
    equivalent(req)
    req = next(fixtures())[1]
    req.plan.study = Study(extinguishers=[], heads=[])
    assert equivalent(req)[1]["reused_checks"] == 0


def test_limits_hinges_and_irrelevant_first():
    req = engine.joint_fixture()
    d1 = req.plan.elements[2]
    d1.properties.swing_side = None
    extra = req.detail.model_copy(update={"door_id": "D1"})
    equivalent(req.model_copy(update={"additional": (*req.additional, extra)}))
    d1.properties.swing_side = "left"
    for door in (req.plan.elements[5], req.plan.elements[-1]):
        door.properties.hinge = None
        h = engine.Hinge(
            door_id=door.id,
            field="hinge",
            allowed_values=("start", "end"),
            source="test",
            confirmed=False,
        )
        req = req.model_copy(update={"additional": (*req.additional, h)})
    assert len(equivalent(req)[0]["candidates"][0]["cases"]) == 16
    d1.properties.swing_side = None
    for data, opts in [
        (req, {}),
        (req.model_copy(update={"additional": (*req.additional, extra)}), {}),
        (engine.fixture(), {"seconds": 0}),
    ]:
        report, counts = equivalent(data, **opts)
        assert not counts["whole_checks"]
        assert all(c["status"] == "NOT_VERIFIED" for c in report["candidates"])


def test_shared_corridor_without_sweep_overlap():
    req = list(stress_fixtures())[1][1]
    req.plan.elements[-2].geometry.coordinates = [[6, 0], [7, 0]]
    report, counts = equivalent(req)
    assert counts["whole_checks"] == 16 and not counts["reused_checks"]
    assert len(report["candidates"][0]["cases"]) == 8


@pytest.mark.parametrize("shape", ["L", "narrow"])
def test_irregular_space_reuse(shape):
    req = next(fixtures())[1]
    if shape == "L":
        req.plan.elements[0].geometry.coordinates = [
            [[0, 0], [8, 0], [8, 6], [1, 6], [1, 4], [0, 4], [0, 0]]
        ]
    else:
        hall = req.plan.elements[1]
        hall.geometry.coordinates = [[[0, -1], [8, -1], [8, 0], [0, 0], [0, -1]]]
        hall.properties.spine = [(0, -0.5), (8, -0.5)]
    report, counts = equivalent(req)
    assert counts["reused_checks"] == 4
    assert all(len(c["cases"]) == 2 for c in report["candidates"])


def test_signature_failure_reverts_to_independent_checks(monkeypatch):
    def unsupported(plan):
        raise ValueError("unknown geometry")

    monkeypatch.setattr(engine, "inspection_key", unsupported)
    assert equivalent(next(fixtures())[1])[1]["whole_checks"] == 8


def test_office_floor():
    from backend.scripts.benchmark_conditional import office_floor

    req = office_floor()
    doors = [e for e in req.plan.elements if e.type == "door"]
    assert len(doors) == 30
    assert sum(not e.properties.swing_side for e in doors) == 4
    report, _ = equivalent(req)
    candidate = report["candidates"][0]
    assert len(candidate["cases"]) == 16
    assert candidate["interacting"] == ["D2:swing_side", "D3:swing_side"]
    assert candidate["status"] == "DEPENDS_ON_ANSWER"
