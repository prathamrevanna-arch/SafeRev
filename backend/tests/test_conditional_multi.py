import csv
import subprocess

import pytest

from backend.app.engine import conditional as engine
from backend.scripts.benchmark_conditional import confirm, fixtures, replay


def test_joint_contrasts_and_followup():
    req = engine.joint_fixture()
    report = engine.run(req)
    c = report["candidates"][0]
    assert len(c["cases"]) == 4
    assert report["next_field"] == "D2:swing_side"
    assert c["interacting"] == ["D2:swing_side", "D3:swing_side"]
    for key, (i, j) in c["contrasts"].items():
        a, b = c["cases"][i], c["cases"][j]
        assert a["passed"] and not b["passed"]
        assert [k for k in a["answers"] if a["answers"][k] != b["answers"][k]] == [key]
    assert (
        engine.run(confirm(req, {"D2:swing_side": "right"}))["next_field"]
        == "D3:swing_side"
    )
    assert engine.run(confirm(req, {"D2:swing_side": "left"}))["next_field"] is None


def depth(rows, greedy):
    """Worst-case questions until every move's verdict is known."""
    variable = [
        {"cases": r, "status": "DEPENDS_ON_ANSWER"}
        for r in rows
        if len({c["passed"] for c in r}) > 1
    ]
    if not variable:
        return 0
    keys = [
        k for k in rows[0][0]["answers"] if len({c["answers"][k] for c in rows[0]}) > 1
    ]
    if greedy:
        key = engine.select(variable)
        assert key in keys
        keys = [key]

    def cost(k):
        return 1 + max(
            depth([[c for c in r if c["answers"][k] == v] for r in rows], greedy)
            for v in {c["answers"][k] for c in rows[0]}
        )

    return min(map(cost, keys))


@pytest.mark.parametrize("index,optimal", [(2, 2), (4, 2)])
def test_exact_oracle(index, optimal):
    req = list(fixtures())[index][1]
    rows = [r["cases"] for r in engine.run(req)["candidates"]]
    assert depth(rows, True) == depth(rows, False) == optimal


def test_oracle_ignores_irrelevant_first_door():
    req = engine.joint_fixture()
    req.plan.elements[2].properties.swing_side = None
    extra = req.detail.model_copy(update={"door_id": "D1"})
    req = req.model_copy(update={"additional": (*req.additional, extra)})
    result = engine.run(req)
    assert result["next_field"] == "D2:swing_side"
    rows = [r["cases"] for r in result["candidates"]]
    assert len(rows[0]) == 8 and depth(rows, True) == depth(rows, False) == 2


def test_hinge_and_cap():
    req = engine.joint_fixture()
    hinges = []
    for door in (req.plan.elements[5], req.plan.elements[-1], req.plan.elements[2]):
        door.properties.hinge = None
        hinges.append(
            engine.Hinge(
                door_id=door.id,
                field="hinge",
                allowed_values=("start", "end"),
                source="test",
                confirmed=False,
            )
        )
    req = req.model_copy(update={"additional": (*req.additional, *hinges)})
    c = engine.run(req)["candidates"][0]
    assert c["status"] == "NOT_VERIFIED" and "limit" in c["reason"] and not c["cases"]
    req.plan.elements[2].properties.hinge = "start"
    req = req.model_copy(update={"additional": req.additional[:-1]})
    c = engine.run(req)["candidates"][0]
    assert len(c["cases"]) == 16 and "D3:hinge" in c["cases"][0]["answers"]


def test_deadline_and_unresolved(monkeypatch):
    req = engine.fixture()

    def slow(*args, **kw):
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    monkeypatch.setattr(engine.subprocess, "run", slow)
    assert all(
        c.status == "NOT_VERIFIED" and "time" in c.reason
        for c in engine.bounded_preview(req).candidates
    )
    req.plan.elements[2].properties.hinge = None
    assert all("Unresolved" in c["reason"] for c in engine.run(req)["candidates"])


def test_stale():
    req = engine.fixture()
    version = engine.run(req)["fingerprint"]
    assert version == engine.fingerprint(
        engine.Preview.model_validate_json(req.model_dump_json())
    )
    assert version != engine.fingerprint(
        req,
        engine.SAFEREV_DEMO_ILLUSTRATIVE_V1.model_copy(update={"version_number": 2}),
    )
    for changed in (
        engine.fixture("left"),
        req.model_copy(update={"moves": (req.moves[1],)}),
    ):
        result = engine.bounded_preview(changed, version)
        assert result.stale and all(
            c.status == "NOT_VERIFIED" and "Stale" in c.reason and not c.cases
            for c in result.candidates
        )
    req.plan.elements[3].geometry.coordinates = [7, 3]
    assert engine.run(req, expected=version)["stale"]


def test_reproducibility(tmp_path, capsys):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    replay(a)
    summary = capsys.readouterr().out
    replay(b)
    assert summary == capsys.readouterr().out and "selective 3 0 1" in summary
    assert a.read_bytes() == b.read_bytes()
    rows = list(csv.DictReader(a.read_text().splitlines()))
    assert len({(r["case_id"], r["baseline"]) for r in rows}) == len(rows) == 24
    assert any(r["outcome_on_reveal"] == "wrong" for r in rows)
