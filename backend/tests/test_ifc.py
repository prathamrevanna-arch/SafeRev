import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app import access, db
from backend.app.engine.geometry import validate_geometry
from backend.app.importers.ifc_importer import MAX_BYTES, import_ifc
from backend.app.main import app

OFFICE = (
    (Path(__file__).parents[2] / "fixtures/layouts/sample_office.ifc")
    .read_bytes()
    .replace(b"\r\n", b"\n")
)


def test_office():
    plan, warnings = validate_geometry(import_ifc(OFFICE))
    assert plan.bounds == (0, -9, 24, 6)
    assert plan.source_units == "mm" and plan.transform.scale_factor_to_m == 0.001
    assert Counter(e.type for e in plan.elements) == {
        "door": 8,
        "room": 6,
        "corridor": 1,
        "wall": 6,
        "furniture": 6,
        "exit": 2,
        "exit_route": 1,
    }
    assert all(e.properties.movable for e in plan.elements if e.type == "furniture")
    doors = [d for d in plan.elements if d.type == "door"]
    assert all(d.properties.connects for d in doors)
    assert doors[0].geometry.coordinates == [[4, 0], [5, 0]]
    assert doors[-1].geometry.coordinates == [[24, -2.1], [24, -0.9]]
    assert doors[-1].properties.width_m == 1.2
    assert [(d.properties.swing_side, d.properties.hinge) for d in doors[:4]] == [
        (None, None),
        (None, None),
        ("left", "start"),
        ("right", "end"),
    ]
    for door in doors[:2]:
        assert door.properties.swing_direction == "UNKNOWN"
        assert any("Unknown swing" in w and door.id in w for w in warnings)


@pytest.mark.parametrize(("prefix", "scale"), [(b"$", 1), (b".CENTI.", 0.01)])
def test_scale_and_ambiguous(prefix, scale):
    source = (
        re.sub(
            rb"(?<![.\d])(\d{3,})\.(?!\d)",
            lambda m: str(float(m[1]) / 1000).encode(),
            OFFICE,
        )
        if scale == 1
        else OFFICE
    )
    plan = import_ifc(
        source.replace(b".MILLI.", prefix).replace(
            b".SINGLE_SWING_LEFT.", b".DOUBLE_SWING_LEFT."
        )
    )
    door = next(e for e in plan.elements if e.id == "IFC-69")
    assert door.properties.swing_side is None
    assert door.properties.width_m == (1 if scale == 1 else 10)
    assert door.properties.ifc_door_operation_issue == "UNSUPPORTED"


def test_l_room_narrow_hall_and_fixed_desk():
    profile = b"""#301=IFCCARTESIANPOINT((-4000.,-3000.));
#302=IFCCARTESIANPOINT((4000.,-3000.));
#303=IFCCARTESIANPOINT((4000.,0.));
#304=IFCCARTESIANPOINT((0.,0.));
#305=IFCCARTESIANPOINT((0.,3000.));
#306=IFCCARTESIANPOINT((-4000.,3000.));
#307=IFCPOLYLINE((#301,#302,#303,#304,#305,#306,#301));
#21=IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#307);"""
    content = (
        OFFICE.replace(b"#21=IFCRECTANGLEPROFILEDEF(.AREA.,$,$,8000.,6000.);", profile)
        .replace(b"24000.,3000.", b"24000.,900.")
        .replace(b"Desk 1", b"Fixed desk")
    )
    plan, _ = validate_geometry(import_ifc(content))
    elements = {e.id: e for e in plan.elements}
    assert len(elements["IFC-25"].geometry.coordinates[0]) == 7
    assert elements["IFC-17"].properties.spine == [(0, -1.5), (24, -1.5)]
    assert elements["IFC-49"].properties.movable is False


def test_type_operation_and_conflict():
    extra = b"""#301=IFCDOORTYPE('0000000000000000000301',$,'Type',$,$,$,$,$,.DOOR.,.SINGLE_SWING_RIGHT.,.F.,$);
#302=IFCRELDEFINESBYTYPE('0000000000000000000302',$,$,$,(#29,#69),#301);
"""
    plan = import_ifc(OFFICE.replace(b"ENDSEC;\nEND-ISO", extra + b"ENDSEC;\nEND-ISO"))
    assert [
        e.properties.swing_side for e in plan.elements if e.id in {"IFC-29", "IFC-69"}
    ] == ["right", None]


@pytest.mark.parametrize(
    "content",
    [
        b"",
        OFFICE[:200],
        OFFICE.replace(b".MILLI.", b".BAD."),
        OFFICE.replace(b"IFCLOCALPLACEMENT($", b"IFCLOCALPLACEMENT(#5"),
        OFFICE.replace(b"IFCRECTANGLEPROFILEDEF", b"IFCCIRCLEPROFILEDEF"),
    ],
)
def test_invalid(content):
    with pytest.raises(ValueError):
        import_ifc(content)


def test_unsupported_is_distinct_from_missing():
    plan = import_ifc(OFFICE.replace(b".SINGLE_SWING_LEFT.", b".SLIDING_TO_LEFT."))
    doors = {e.id: e for e in plan.elements if e.type == "door"}
    assert doors["IFC-69"].properties.ifc_door_operation_issue == "UNSUPPORTED"
    assert doors["IFC-69"].properties.swing_side is None
    assert doors["IFC-29"].properties.ifc_door_operation_issue is None
    assert doors["IFC-29"].properties.swing_direction == "UNKNOWN"


def test_fire_exit_flag_not_door_name():
    named_only = OFFICE.replace(b"IFCBOOLEAN(.T.)", b"IFCBOOLEAN(.F.)")
    plan = import_ifc(named_only)
    assert not any(e.type == "exit" for e in plan.elements)
    assert any("No confirmed IFC FireExit flag" in warning for warning in plan.warnings)
    unnamed = OFFICE.replace(b"West exit", b"Door W").replace(b"East exit", b"Door E")
    assert sum(e.type == "exit" for e in import_ifc(unnamed).elements) == 2


def test_space_boundaries_supply_connection_without_coincident_midpoint():
    content = OFFICE.replace(b"4000.,0.", b"4000.,25.")
    extra = b"""#904=IFCRELSPACEBOUNDARY('0000000000000000000904',$,$,$,#25,#29,$,.PHYSICAL.,.INTERNAL.);
#905=IFCRELSPACEBOUNDARY('0000000000000000000905',$,$,$,#17,#29,$,.PHYSICAL.,.INTERNAL.);
"""
    plan = import_ifc(content.replace(b"ENDSEC;\nEND-ISO", extra + b"ENDSEC;\nEND-ISO"))
    door = next(e for e in plan.elements if e.id == "IFC-29")
    assert door.properties.connects == ("IFC-17", "IFC-25")
    assert not any(
        "Geometry-inferred door connections: IFC-29" in w for w in plan.warnings
    )


def test_interior_fire_exit_flag_does_not_invent_an_exit():
    content = OFFICE.replace(b"(#181,#185),#902", b"(#29,#181,#185),#902")
    plan = import_ifc(content)
    assert not any(e.id == "IFC-29-exit" for e in plan.elements)
    assert any("IFC FireExit marker not connected: IFC-29" in w for w in plan.warnings)


def test_conditional_does_not_verify_an_unsupported_door():
    from backend.app.engine.conditional import fixture, run

    req = fixture()
    door = next(e for e in req.plan.elements if e.id == "D2")
    door.properties.ifc_door_operation_issue = "UNSUPPORTED"
    report = run(req)
    assert all(c["status"] == "NOT_VERIFIED" for c in report["candidates"])
    assert "IFC door operation" in report["candidates"][0]["reason"]


def test_import_api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ifc.sqlite3")
    monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: 600))
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Office"}).json()[
            "project_id"
        ]
        path = f"/api/v1/projects/{project}/layouts"

        def upload(name="office.ifc", content=OFFICE):
            return client.post(path + "/ifc/import", files={"file": (name, content)})

        assert upload("bad.json").status_code == 415
        assert upload(content=b"bad").status_code == 422
        assert upload(content=b"x" * (MAX_BYTES + 1)).status_code == 413
        response = upload()
        assert response.status_code == 201
        saved = client.get(path).json()["layouts"]
        assert len(saved) == 1
        assert saved[0]["layout"] == response.json()["layout"]
        assert sum("Unknown swing" in w for w in response.json()["warnings"]) == 2
        assert [upload().status_code for _ in range(5)] == [201] * 4 + [429]
