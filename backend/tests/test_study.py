from pathlib import Path

import pytest
from pydantic import ValidationError
from shapely.geometry import Point

from backend.app.engine.applier import door_sweep, turn
from backend.app.engine.navigation import Navigation
from backend.app.engine.rules import SAFEREV_DEMO_ILLUSTRATIVE_V1, assess_layout
from backend.app.engine.study import analyze
from backend.app.models.layout import LayoutDocument, Study


def plan(label="A"):
    return LayoutDocument.model_validate_json(
        (
            Path(__file__).resolve().parents[2] / f"fixtures/layouts/c03_v{label}.json"
        ).read_text(encoding="utf-8-sig")
    )


def test_study_opt_in_and_revision_round_trip():
    x = plan()
    x.study = Study()
    assert not {"ext", "sprinkler"}.intersection(analyze(x, x.study))
    x.study = Study(extinguishers=[], heads=[])
    restored = LayoutDocument.model_validate_json(x.model_dump_json())
    rows = {
        row.rule_id: row.status
        for row in assess_layout(
            restored, SAFEREV_DEMO_ILLUSTRATIVE_V1
        ).rule_evaluations
    }
    assert rows["EXT"] == rows["HEADS"] == "FAIL"
    assert rows["R05"] == "PASS" and "R06" in rows


def test_moving_cabinet_disconnects_station_and_exit():
    s = Study(extinguishers=[(12, 2)], preset="high")
    a, b = (analyze(plan(v), s) for v in "AB")
    assert a["ext"]["limit"] == 15 and a["ext"]["rating"] == 4
    assert a["ext"]["route"][-1] == (12, 2)
    assert a["travel"]["missing"] == a["ext"]["missing"] == 0
    assert b["travel"]["missing"] == b["ext"]["missing"] > 0
    assert Navigation(plan("B")).status("ROOM-01") == "FAIL"


def test_study_rejects_inaccessible_marker():
    with pytest.raises(ValueError, match="inside"):
        analyze(plan(), Study(extinguishers=[(1.5, 1.5)]))
    with pytest.raises(ValidationError):
        Study(distance=float("nan"))


def test_sprinkler_coverage_stops_at_room_and_respects_exclusions():
    s = Study(heads=[(3, 2), (3.1, 2)], radius=15, exclude=["CORR-01"])
    m = analyze(plan(), s, True)
    assert any("too close" in c for c in m["sprinkler"]["conflicts"])
    assert all(d is None for x, y, d in m["sprinkler"]["cells"] if x > 10)
    assert all(x <= 4 or x >= 10 for x, y, d in m["sprinkler"]["cells"])
    assert any(h["point"][0] > 10 for h in m["hints"])


def test_adding_a_suggested_station_improves_access():
    s = Study(extinguishers=[])
    m = analyze(plan(), s, True)
    s.extinguishers = [m["hints"][0]["point"]]
    assert analyze(plan(), s)["ext"]["outside"] < m["ext"]["outside"]


def test_swing_direction_and_front_rotation():
    door = next(e for e in plan().elements if e.id == "DOOR-01")
    door.properties.hinge = "start"
    door.properties.swing_side = "left"
    assert door_sweep(door).contains(Point(3.7, 1.8))
    door.properties.swing_side = "right"
    assert not door_sweep(door).contains(Point(3.7, 1.8))
    assert [turn("S", d) for d in (0, 90, 180, 270)] == list("SENW")


def test_spacing_and_perimeter_limits():
    s = Study(heads=[(0.5, 2), (3.5, 2)], radius=5, span=2, wall_limit=1)
    issues = analyze(plan(), s)["sprinkler"]["conflicts"]
    assert any("groups" in c for c in issues)
    assert any("perimeter" in c for c in issues)


def test_same_start_is_not_silently_moved_when_blocked():
    s = Study(extinguishers=[(12, 2)])
    for k in ("travel", "ext"):
        a, b = [analyze(plan(v), s, start=(0.5, 3.5))[k] for v in "AB"]
        assert a["origin"] == b["origin"] == (0.5, 3.5)
        assert a["space"] == b["space"] == "ROOM-01"
        assert a["route"][0] == a["origin"]
        assert a["destination"] == ("EXIT-01" if k == "travel" else "EXT 1")
        assert a["distance"] > 0 and b["distance"] is None and not b["route"]
        assert b["maximum"] > 0


def test_start_cannot_land_on_furniture_or_outside():
    for pt in [(1.4, 1.4), (-1, 4)]:
        m = analyze(plan(), Study(), start=pt)
        assert m["invalid_start"] and not m["travel"]["route"]
    m = analyze(plan(), Study(), start=(11.04, 2.03))
    assert m["travel"]["origin"] == (11, 2)
    assert m["travel"]["distance"] < m["travel"]["maximum"]


def test_no_equipment_has_no_invented_route():
    m = analyze(plan(), Study(extinguishers=[]), start=(11, 2))
    assert m["ext"]["destination"] is None
    assert m["ext"]["missing"] == len(m["ext"]["cells"])


@pytest.mark.parametrize("label", ["A", "B"])
def test_automatic_layout_rechecks_full_sample_and_preserves_source(label):
    x = plan(label)
    s = Study(heads=[], extinguishers=[])
    results = analyze(x, s, True)
    hints = results["hints"]
    heads = [h["point"] for h in hints if h["kind"] == "heads"]
    units = [h["point"] for h in hints if h["kind"] == "extinguishers"]
    assert len(heads) == 10
    assert len(units) == (1 if label == "A" else 2)
    assert s.extinguishers == s.heads == [] and x.study is None
    assert all(h["space"] and h["gain"] > 0 for h in hints)
    preview = analyze(x, Study(heads=heads, extinguishers=units), True)
    assert preview["ext"]["outside"] == preview["sprinkler"]["outside"] == 0
    assert not preview["sprinkler"]["conflicts"]
    assert not preview["hints"]


def test_head_search_does_not_propose_in_excluded_room():
    m = analyze(plan(), Study(heads=[], exclude=["ROOM-02"]), True)
    assert m["hints"] and all(h["space"] != "ROOM-02" for h in m["hints"])


def test_fixed_heads_complete_the_grid_and_match_projection():
    s = Study(heads=[(1, 3), (11, 1)])
    m = analyze(plan("B"), s, True)
    assert m["sprinkler"]["outside"] > 0 and len(m["hints"]) == 8
    preview = m["sprinkler"]["projected"]
    assert not preview["outside"] and not preview["conflicts"]
    s.heads.extend(h["point"] for h in m["hints"])
    actual = analyze(plan("B"), s)["sprinkler"]
    assert all(actual[key] == value for key, value in preview.items())
    s.exclude = ["ROOM-01"]
    excluded = analyze(plan("B"), s)["sprinkler"]
    assert not excluded["conflicts"] and len(excluded["rooms"]) == 2


def test_explain_station_selection():
    m = analyze(plan("B"), Study(extinguishers=[]), True)
    assert m["ext"]["components"] == 2
    assert m["ext"]["tested"] >= 2
    assert [h["gain"] for h in m["hints"]] == [234, 169]
    assert all(h["longest"] <= m["ext"]["limit"] for h in m["hints"])
    assert m["hints"][0]["areas"] == ["CORR-01", "ROOM-01"]


def test_move_preserves_station_access_even_when_resolving_obstruction():
    from backend.app.engine.applier import apply_proposal

    x = plan("B")
    move = {"action": "move_element", "element_id": "FURN-012", "dx": 3.25, "dy": 0}
    assert apply_proposal(x, move).valid
    for p in [(12, 2), (11, 2)]:
        x.study = Study(extinguishers=[p])
        result = apply_proposal(x, move)
        assert not result.valid and "extinguisher" in result.error
    x.study = Study(extinguishers=[(5.25, 1.75)])
    assert apply_proposal(x, move).valid


def test_station_cannot_be_isolated_by_a_distant_move():
    from backend.app.engine.applier import apply_proposal

    x = plan("A")
    x.study = Study(extinguishers=[(12, 2)])
    a, b = [next(e for e in plan(v).elements if e.id == "FURN-012") for v in "AB"]
    from backend.app.engine.geometry import physical_shape

    c, d = physical_shape(a).centroid, physical_shape(b).centroid
    result = apply_proposal(
        x, {"action": "move_element", "element_id": a.id, "dx": d.x - c.x, "dy": d.y - c.y}
    )
    assert not result.valid and "extinguisher" in result.error
