from math import dist

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from shapely.geometry import LineString, Point

from backend.app.engine.egress import EgressRequest, run
from backend.app.main import app
from backend.app.models.layout import Study
from backend.tests.test_study import plan


def scenario(x, mode="block", **options):
    snapshot = x.model_dump_json()
    r = run(EgressRequest(plan=x, mode=mode, **options))
    assert x.model_dump_json() == snapshot
    return r


def test_closed_exit_separates_preexisting_failures():
    r = scenario(plan("B"))
    assert r["rooms"]["ROOM-01"]["prior"] == 169
    assert r["rooms"]["ROOM-01"]["lost"] == 0
    assert r["sweep"] == [{"id": "EXIT-01", "lost": 169}]
    assert not r["route"]


def test_disk_removes_crossing_edges_and_tracks_same_origin():
    r = scenario(plan(), center=(7, 2), radius=1)
    assert r["rooms"]["ROOM-01"]["lost"] > 0
    assert r["rooms"]["ROOM-02"]["open"] > 0
    assert r["rooms"]["CORR-01"]["zone"] > 0
    assert LineString(r["route"]).distance(Point(7, 2)) > 1.45
    assert r["after"] >= r["before"]
    with pytest.raises(ValueError, match="inside"):
        scenario(plan(), center=(-9, 9))


def test_redundant_exit_remains_and_changes_route():
    x = plan()
    second = next(e for e in x.elements if e.type == "exit").model_copy(deep=True)
    second.id = "WEST"
    second.geometry.coordinates = [5, 1]
    x.elements.append(second)
    r = scenario(x, closed="EXIT-01")
    assert r["to"] == "WEST" and r["after"] > r["before"]
    assert len(r["sweep"]) == 2 and not any(i["lost"] for i in r["sweep"])


def test_no_exit_never_creates_a_route_or_sign():
    x = plan()
    x.elements = [e for e in x.elements if e.type != "exit"]
    for mode in ["signs", "block"]:
        with pytest.raises(ValueError, match="exit"):
            scenario(x, mode)


def test_door_conflicts_and_directed_swing():
    x = plan()
    assert all(d["unknown"] for d in scenario(x, "doors")["doors"])
    door = next(e for e in x.elements if e.type == "door")
    door.properties.hinge = "start"
    door.properties.swing_side = "right"
    x.study = Study(extinguishers=[(4.3, 1.9)])
    duplicate = door.model_copy(deep=True)
    duplicate.id = "CLASH"
    x.elements.append(duplicate)
    out = scenario(x, "doors")["doors"][0]
    assert set(out["hits"]) == {"CLASH", "Extinguisher 1"}
    assert out["pinches"][0]["remaining"] == pytest.approx(0.5)
    assert out["pinches"][0]["original"] == pytest.approx(2)
    door.properties.swing_side = "left"
    room = next(e for e in x.elements if e.id == "ROOM-01")
    room.properties.occupancy_count = 20
    assert not scenario(x, "doors")["doors"][0]["notes"]
    inward = scenario(x, "doors", threshold=20)["doors"][0]
    assert inward["inward"] == "ROOM-01" and inward["notes"] and not inward["hits"]


def test_visible_chains_end_at_a_marked_exit():
    result = scenario(plan(), "signs")
    seen = {"EXIT-01": (10, 2)}
    assert result["signs"] and result["direct"] < result["reachable"]
    assert (
        result["direct"] + sum(s["gain"] for s in result["signs"]) + result["remaining"]
        == result["reachable"]
    )
    for i, s in enumerate(result["signs"], 1):
        assert seen[s["next"]] == s["to"]
        assert dist(s["point"], s["to"]) <= 8
        seen[f"Sign {i}"] = s["point"]
    blocked = scenario(plan("B"), "signs")
    assert all(v == "prior" for x, y, v in blocked["cells"] if x < 4)
    assert sum(v == "prior" for x, y, v in blocked["cells"]) == 234
    assert scenario(plan(), "signs", reach=1)["direct"] < result["direct"]


def test_api_validation_and_unchanged_document():
    with pytest.raises(ValidationError):
        EgressRequest(plan=plan(), mode="block", radius=-2)
    with TestClient(app) as client:
        doc = plan().model_dump(mode="json")
        for mode in ("doors", "signs", "block"):
            response = client.post("/api/v1/egress", json={"plan": doc, "mode": mode})
            assert response.status_code == 200 and response.json()["mode"] == mode
        assert (
            client.post(
                "/api/v1/egress", json={"plan": doc, "mode": "block", "closed": "fake"}
            ).status_code
            == 422
        )
