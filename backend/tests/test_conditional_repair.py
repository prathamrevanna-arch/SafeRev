import pytest
from pydantic import ValidationError

from backend.app.engine.conditional import Preview, fixture, run


def test_spots_and_paired_evidence(monkeypatch):
    from backend.app.engine import navigation

    builds = []
    original = navigation.Navigation

    def count(*args):
        builds.append(1)
        return original(*args)

    monkeypatch.setattr(navigation, "Navigation", count)
    req = fixture()
    snapshot = req.model_dump_json()
    result = run(req)
    a, b, c = result["candidates"]
    assert req.model_dump_json() == snapshot
    assert len(builds) == 8
    assert a["status"] == "PASSES_ALL_TESTED" and len(a["cases"]) == 2
    assert all(case["passed"] and not case["after"]["failed"] for case in a["cases"])
    assert b["status"] == "DEPENDS_ON_ANSWER"
    left, right = b["cases"]
    assert left["swing_side"] == "left" and not left["passed"]
    assert right["swing_side"] == "right" and right["passed"]
    assert result["question"] == "Check Door D2 first"

    def hits(case, stage):
        return next(d["hits"] for d in case[stage]["doors"] if d["id"] == "D2")

    assert not hits(left, "before") and not hits(right, "after")
    assert hits(left, "after") == ["Cabinet"]
    assert c["status"] == "REJECTED" and "EXIT_OBSTRUCTION" in c["reason"]
    assert all(not case["passed"] for case in c["cases"])


@pytest.mark.parametrize("values", [[], ["left"], ["left", "left"], ["front", "right"]])
def test_invalid_cases(values):
    data = fixture().model_dump()
    data["detail"]["allowed_values"] = values
    with pytest.raises(ValidationError):
        Preview.model_validate(data)


def test_unknown_and_timeout():
    req = fixture()
    assert all(r["status"] == "NOT_VERIFIED" for r in run(req, seconds=0)["candidates"])
    next(e for e in req.plan.elements if e.id == "D2").properties.hinge = None
    assert all(r["status"] == "NOT_VERIFIED" for r in run(req)["candidates"])


def test_l_room_narrow_hall_and_confirmed_swing():
    req = fixture("right")
    room, hall = req.plan.elements[:2]
    room.geometry.coordinates = [
        [[0, 0], [8, 0], [8, 6], [4, 6], [4, 4], [0, 4], [0, 0]]
    ]
    hall.geometry.coordinates = [[[0, -1], [8, -1], [8, 0], [0, 0], [0, -1]]]
    hall.properties.spine = [(0, -0.5), (8, -0.5)]
    a, b, c = run(req)["candidates"]
    assert a["status"] == "REJECTED" and "contained" in a["reason"]
    assert b["status"] == "PASSES_ALL_TESTED" and len(b["cases"]) == 1
    assert c["status"] == "REJECTED"


def test_unbounded_move_and_partial_coverage(monkeypatch):
    from backend.app.engine import conditional

    data = fixture().model_dump()
    data["moves"][0]["dx"] = 50
    assert (
        run(Preview.model_validate(data))["candidates"][0]["status"] == "NOT_VERIFIED"
    )
    original = conditional.inspect

    def incomplete(plan, profile):
        if (
            next(e for e in plan.elements if e.id == "D2").properties.swing_side
            == "right"
        ):
            raise TimeoutError("missing second case")
        return original(plan, profile)

    monkeypatch.setattr(conditional, "inspect", incomplete)
    assert all(
        r["status"] == "NOT_VERIFIED" and len(r["cases"]) == 1
        for r in run(fixture())["candidates"]
    )


def test_preview_quota_and_contract(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from backend.app import access, db
    from backend.app.main import app

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "preview.sqlite3")
    monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: 600))
    path = "/api/v1/conditional-repair"
    with TestClient(app) as client:
        payload = fixture().model_dump(mode="json")
        response = client.post(path, json=payload)
        assert response.status_code == 200
        body = response.json()
        assert body["request"] == payload
        assert body["question"] == "Check Door D2 first"
        codes = [
            client.post(path, json={"example": "D2", "answer": "left"}).status_code
            for _ in range(8)
        ]
        assert codes == [200] * 7 + [429]
        client.cookies.clear()
        payload["detail"]["allowed_values"] = []
        assert client.post(path, json=payload).status_code == 422


def test_move_limits_and_contradictory_answers():
    req = fixture()
    for moves in [[], [req.moves[0]] * 2, [*req.moves, req.moves[0]]]:
        with pytest.raises(ValidationError):
            Preview.model_validate({**req.model_dump(), "moves": moves})
    next(e for e in req.plan.elements if e.id == "D2").properties.swing_side = "left"
    with pytest.raises(ValidationError):
        Preview.model_validate(req.model_dump())


def test_new_obstruction_rejects_cleared_target():
    req = fixture()
    route = next(e for e in req.plan.elements if e.id == "Route").model_copy(deep=True)
    route.id = "Other"
    route.geometry.coordinates = [[1, 4.5], [6, 4.5]]
    req.plan.elements.append(route)
    a = run(req)["candidates"][0]
    assert a["status"] == "REJECTED"
    for case in a["cases"]:
        assert case["before"]["failed"] == ["EXIT_OBSTRUCTION:Route:Cabinet"]
        assert case["after"]["failed"] == ["EXIT_OBSTRUCTION:Other:Cabinet"]


def test_study_checks_frozen_and_missing_coverage(monkeypatch):
    from backend.app.engine import conditional
    from backend.app.models.layout import Study

    req = fixture()
    req.plan.study = Study(extinguishers=[], heads=[])
    assert run(req)["checks"][5:9] == ["R05", "R06", "EXT", "HEADS"]
    original = conditional.assess_layout

    def incomplete(*args, **kwargs):
        result = original(*args, **kwargs)
        result.rule_evaluations.pop()
        return result

    monkeypatch.setattr(conditional, "assess_layout", incomplete)
    assert all(r["status"] == "NOT_VERIFIED" for r in run(fixture())["candidates"])


def test_quarter_turn_matches_rendered_geometry():
    from backend.app.engine.geometry import to_shapely

    data = fixture().model_dump()
    data["moves"][0]["angle_deg"] = 90
    a = run(Preview.model_validate(data))["candidates"][0]
    assert a["status"] == "PASSES_ALL_TESTED"
    for case in a["cases"]:
        assert to_shapely(case["moved"].geometry).bounds == pytest.approx(
            (2.05, 4.25, 2.45, 4.75)
        )
