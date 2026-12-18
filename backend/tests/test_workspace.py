import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.main import app

PROFILE = "saferev-demo-illustrative-v1"
ROOT = "/api/v1"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "workspace.sqlite3")
    with TestClient(app) as client:
        pid = client.post(
            ROOT + "/projects", json={"name": "private", "profile_version_id": PROFILE}
        ).json()["project_id"]
        yield client, ROOT + "/projects/" + pid
    db.DB_PATH.unlink()


def upload(client, url, version="B", edit=None):
    doc = json.loads(
        Path(f"fixtures/layouts/c03_v{version}.json").read_text(encoding="utf-8-sig")
    )
    if edit:
        edit(doc)
    return client.post(
        url + "/layouts", json={"layout_document": doc, "version_label": version}
    )


def test_current_history_isolation_and_concurrent_adoption(workspace):
    c, url = workspace
    version = upload(c, url).json()["layout_version_id"]
    query = {"layout_version_id": version, "profile_version_id": PROFILE}
    for _ in range(2):
        check = c.post(url + "/check", json=query).json()
        assert (
            len(c.get(url + "/findings").json()["findings"])
            == len(check["findings"])
            == 13
        )
    assert len(c.get(url + "/history").json()) == 2
    request = dict(
        **query,
        objective="Use the nearest wall",
        target_finding_key="CORRIDOR_CLEARANCE:CORR-01",
        ask_provider=False,
        preferences={"room": "ROOM-02"},
    )
    options = c.post(ROOT + "/agnes/runs", json=request).json()["alternatives"]
    assert len(options) >= 2
    assert all("ROOM-02" in item["proposal"]["reason"] for item in options)
    locked = {**request, "preferences": {"locked": ["FURN-012"]}}
    assert c.post(ROOT + "/agnes/runs", json=locked).json()["result"] is None

    def path(i):
        return ROOT + "/verifications/" + options[i]["verification_id"] + "/approve"

    decision = {"decision": "APPROVED", "reviewer_note": "Reviewed"}
    other = TestClient(app)
    assert other.get(ROOT + "/projects").json() == []
    assert other.get(url + "/report").status_code == 404
    assert other.post(path(0), json=decision).status_code == 404
    assert other.post(ROOT + "/agnes/runs", json=request).status_code == 404
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda i: c.post(path(i), json=decision), [0, 1]))
    assert sorted(r.status_code for r in replies) == [201, 409]
    i = next(i for i, r in enumerate(replies) if r.status_code == 201)
    assert c.post(path(i), json=decision).json() == replies[i].json()
    assert c.post(path(i), json={"decision": "REJECTED"}).status_code == 409
    db.init_db()
    saved = c.get(url + "/layouts").json()["layouts"]
    assert len(saved) == 2 and saved[1]["parent_id"] == version
    assert (
        c.get(url + "/report").json()["approvals"][0]["adopted_id"]
        == saved[1]["layout_version_id"]
    )
    assert not any(
        f["status"] == "FAIL" for f in c.get(url + "/findings").json()["findings"]
    )
    assert (
        sum(
            f["status"] == "FAIL"
            for f in c.get(url + "/findings", params=query).json()["findings"]
        )
        == 3
    )


def test_invalid_coordinates_and_barrier(workspace):
    c, url = workspace

    def malformed(doc):
        doc["elements"][0]["geometry"]["coordinates"][0][0][0] = "oops"

    assert upload(c, url, "A", malformed).status_code == 422

    def wall(doc):
        doc["elements"].append(
            {
                "type": "wall",
                "id": "PART",
                "geometry": {"kind": "linestring", "coordinates": [[6, 1], [6, 3]]},
            }
        )

    version = upload(c, url, "A", wall).json()["layout_version_id"]
    checks = c.post(
        url + "/check",
        json={"layout_version_id": version, "profile_version_id": PROFILE},
    ).json()["rule_evaluations"]
    assert {r["rule_id"] for r in checks if r["status"] == "FAIL"} >= {"R03", "R04"}


def test_ranking_only_recommends_verified_moves(workspace):
    from types import SimpleNamespace

    from backend.app.routers.verification import get_agnes_client

    class Fake:
        def propose_fix(self, context):
            return SimpleNamespace(
                usage={},
                cost_status="not_applicable",
                transient_retries=0,
                proposal=SimpleNamespace(
                    action="move_element",
                    element_id="FURN-012",
                    dx=300,
                    dy=500,
                    angle_deg=90,
                ),
            )

    c, url = workspace
    version = upload(c, url).json()["layout_version_id"]
    query = {"layout_version_id": version, "profile_version_id": PROFILE}
    c.post(url + "/check", json=query).raise_for_status()
    app.dependency_overrides[get_agnes_client] = Fake
    try:
        response = c.post(
            ROOT + "/agnes/runs",
            json={
                **query,
                "objective": "Move to a clear location",
                "target_finding_key": "CORRIDOR_CLEARANCE:CORR-01",
                "ask_provider": True,
                "preferences": {"room": "ROOM-02"},
            },
        )
        response.raise_for_status()
        initial = response.json()
        assert initial["state"] == "RUNNING" and initial["alternatives"]
        path = url + "/ranking/" + initial["run_id"]
        final = c.get(path).json()
        assert final["state"] == "COMPLETE"
        assert final["alternatives"] == initial["alternatives"]
        assert "did not select" in final["stop_reason"]
        with TestClient(app) as other:
            assert other.get(path).status_code == 404
            assert other.cookies.get("sr_session")
    finally:
        app.dependency_overrides.pop(get_agnes_client)


def test_ranking_promotes_second_checked_move(workspace):
    from types import SimpleNamespace

    from backend.app.routers.verification import get_agnes_client

    class Fake:
        def propose_fix(self, context):
            moves = json.loads(context.objective.split("angle_deg. ")[-1])
            return SimpleNamespace(
                usage={},
                cost_status="not_applicable",
                transient_retries=0,
                model="test",
                proposal=SimpleNamespace(**moves[1]),
            )

    client, url = workspace
    version = upload(client, url).json()["layout_version_id"]
    query = {"layout_version_id": version, "profile_version_id": PROFILE}
    client.post(url + "/check", json=query).raise_for_status()
    app.dependency_overrides[get_agnes_client] = Fake
    try:
        initial = client.post(
            ROOT + "/agnes/runs",
            json={
                **query,
                "objective": "Choose a checked move",
                "target_finding_key": "CORRIDOR_CLEARANCE:CORR-01",
                "preferences": {"room": "ROOM-02"},
                "ask_provider": True,
            },
        ).json()
        final = client.get(url + "/ranking/" + initial["run_id"]).json()
        assert initial["result"] != initial["alternatives"][1]
        assert final["result"] == final["alternatives"][0] == initial["alternatives"][1]
        assert final["stop_reason"].startswith("Agnes recommends option 1")
    finally:
        app.dependency_overrides.pop(get_agnes_client)
