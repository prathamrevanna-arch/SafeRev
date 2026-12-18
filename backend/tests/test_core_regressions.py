import pytest
from shapely.geometry import box

from backend.app.engine.study import analyze
from backend.app.models.layout import Study
from backend.tests.test_study import plan


def floor(w=4, h=3):
    doc = plan()
    doc.elements = [doc.elements[0]]
    doc.elements[0].geometry.coordinates = [list(box(0, 0, w, h).exterior.coords)]
    return doc


def wall(a, b):
    item = plan().elements[3]
    item.id, item.type = "wall", "wall"
    item.geometry.coordinates = [a, b]
    item.properties.thickness_m = 0.2
    item.properties.connects = None
    return item


@pytest.mark.parametrize("preset", ["moderate", "us-a"])
def test_rectangular_protection(preset):
    doc = floor()
    s = Study(heads=[(2, 1.5)], preset=preset)
    result = analyze(doc, s)["sprinkler"]
    assert not result["outside"] and not result["conflicts"]
    assert [h["point"] for h in analyze(doc, Study(heads=[]), True)["hints"]] == [
        (2, 1.5)
    ]
    s.heads = [(2.01, 1.5)]
    assert analyze(doc, s)["sprinkler"]["conflicts"]
    s.heads = [(1, 1.5), (5, 1.5)]
    assert any(
        "S x L" in c
        for c in analyze(floor(6, 3), s.model_copy(update={"area": 10}))["sprinkler"][
            "conflicts"
        ]
    )


def test_open_ceiling_seam_and_wall():
    doc = floor(2, 3)
    corridor = plan().elements[1]
    corridor.geometry.coordinates = [list(box(2, 0, 4, 3).exterior.coords)]
    doc.elements.append(corridor)
    s = Study(heads=[(2, 1.5)])
    result = analyze(doc, s)["sprinkler"]
    assert not result["outside"] and not result["conflicts"]
    assert sum(row["heads"] for row in result["rooms"]) == 1
    assert len(analyze(doc, Study(heads=[]), True)["hints"]) == 1
    doc.elements.append(wall((2, 0), (2, 3)))
    assert analyze(doc, s)["sprinkler"]["outside"]


def test_l_shape_and_column_do_not_require_visibility_between_heads():
    doc = floor()
    doc.elements[0].geometry.coordinates = [
        [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4), (0, 0)]
    ]
    s = Study(heads=[(3.25, 1), (1, 3.25)], radius=4, wall_limit=4, span=8)
    for column in (False, True):
        if column:
            doc = floor(4, 4)
            doc.elements.append(wall((2, 1.75), (2, 2.25)))
            s.heads = [(1, 2), (3, 2)]
        result = analyze(doc, s)["sprinkler"]
        assert not any("groups" in c for c in result["conflicts"])


def test_station_count_even_with_complete_travel_coverage():
    doc = floor(25, 20)
    s = Study(preset="moderate", extinguishers=[(12.5, 10)])
    result = analyze(doc, s, True)
    assert result["ext"]["outside"] == 0
    assert result["ext"]["minimum"] == 4
    units = s.extinguishers + [h["point"] for h in result["hints"]]
    assert len(set(units)) == len(units) == 4
    assert not analyze(doc, s.model_copy(update={"extinguishers": units}), True)[
        "hints"
    ]


def test_door_width_host_and_return_wall():
    from backend.tests.test_egress import scenario

    doc = plan()
    door = doc.elements[3]
    door.properties.hinge = "start"
    door.properties.swing_side = "right"
    door.properties.width_m = 1.5
    doc.elements.append(wall((4, 0), (4, 4)))
    other = wall((5.25, 1.5), (5.25, 2))
    other.id = "obstacle"
    doc.elements.append(other)
    row = scenario(doc, "doors")["doors"][0]
    assert row["hits"] == ["obstacle"]
    assert row["arc"][-1] == pytest.approx((5.5, 1.5))
    door.properties.width_m = 0.9
    assert scenario(doc, "doors")["doors"][0]["hits"] == []


@pytest.mark.parametrize("kind", ["equipment", "furniture"])
def test_direct_sign_over_low_objects_across_open_corridor(kind):
    from backend.tests.test_egress import scenario

    doc = plan()
    left, right, exit_marker, object_ = [doc.elements[i] for i in (0, 1, 5, 7)]
    doc.elements = [left, right, exit_marker, object_]
    left.type = "corridor"
    left.geometry.coordinates = [list(box(0, 0.5, 4, 3.5).exterior.coords)]
    right.geometry.coordinates = [list(box(4, 0.5, 10, 3.5).exterior.coords)]
    object_.type = kind
    object_.geometry.coordinates = [list(box(6, 1.9, 6.2, 2.1).exterior.coords)]

    def visible():
        return next(
            v for x, y, v in scenario(doc, "signs")["cells"] if (x, y) == (3, 2)
        )

    assert visible() == "open"
    object_.properties.full_height = True
    assert visible() in {"blind", "linked"}
    doc.elements[-1] = wall((6, 1.9), (6, 2.1))
    assert visible() in {"blind", "linked"}


def test_narrow_corridor_spacing():
    doc = floor(8, 1)
    doc.elements[0].type = "corridor"
    s = Study(heads=[(2, 0.5), (6, 0.5)])
    result = analyze(doc, s)["sprinkler"]
    assert result["outside"] == 0 and not result["conflicts"]
    s.heads = [(1.99, 0.5), (6.01, 0.5)]
    assert analyze(doc, s)["sprinkler"]["conflicts"]


def test_egress_expensive_quota(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from backend.app import access, db
    from backend.app.main import app

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "quota.sqlite3")
    monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: 600))
    with TestClient(app) as client:
        payload = {"plan": plan().model_dump(mode="json"), "mode": "doors"}
        codes = [
            client.post("/api/v1/egress", json=payload).status_code for _ in range(9)
        ]
        assert codes == [200] * 8 + [429]


def test_reuse_navigation_for_station_and_study(monkeypatch):
    from backend.app.engine.applier import apply_proposal
    from backend.app.engine.navigation import Navigation, NavigationCache
    from backend.app.engine.rules import SAFEREV_DEMO_ILLUSTRATIVE_V1 as profile
    from backend.app.engine.rules import assess_layout

    doc = plan("B")
    doc.study = Study(extinguishers=[(5.25, 1.75)])
    original = Navigation.__init__
    builds = []

    def count(self, layout, *args):
        builds.append(layout.layout_version_id)
        original(self, layout, *args)

    monkeypatch.setattr(Navigation, "__init__", count)
    source = NavigationCache()
    assess_layout(doc, profile, navigation=source)
    for dx in [3.25, 3.5]:
        candidate = NavigationCache()
        result = apply_proposal(
            doc,
            {"action": "move_element", "element_id": "FURN-012", "dx": dx, "dy": 0},
            source_nav=source,
            candidate_nav=candidate,
        )
        assert result.valid
        rows = assess_layout(
            result.working_copy, profile, navigation=candidate
        ).rule_evaluations
        assert {"R03", "EXT"} <= {r.rule_id for r in rows}
    assert len(builds) == 3
    assert source.get(doc, 0.1) is not source.get(doc)


def test_rotated_rectangle_uses_local_axes():
    from shapely.affinity import rotate

    doc = floor()
    doc.elements[0].geometry.coordinates = [
        list(rotate(box(0, 0, 4, 3), 33).exterior.coords)
    ]
    result = analyze(doc, Study(heads=[]), True)
    assert len(result["hints"]) == 1
    assert result["hints"][0]["point"] == pytest.approx((2, 1.5))
    assert result["sprinkler"]["projected"]["outside"] == 0
    assert not result["sprinkler"]["projected"]["conflicts"]
