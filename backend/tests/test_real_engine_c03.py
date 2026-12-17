"""Integration tests using A's real rule engine on the C03 fixture.

These tests import ``backend.app.engine.rules.run_all_rules`` directly
(NOT ``backend.tests.mocks``) and exercise the applier + verifier pipeline
against the actual deterministic rule engine.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.ai.agnes_client import AgnesClient
from backend.app.engine.applier import apply_proposal
from backend.app.engine.rules import run_all_rules
from backend.app.engine.verifier import evaluate_verification
from backend.app.main import app
from backend.app.models.layout import LayoutDocument, RuleConfig, RuleFinding
from backend.app.models.verification import ProposalAction
from backend.app.routers.verification import get_agnes_client
from backend.tests.mocks import default_rule_config

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "layouts"


@pytest.fixture()
def layout_a() -> LayoutDocument:
    raw = (FIXTURES / "c03_vA.json").read_text(encoding="utf-8-sig")
    return LayoutDocument.model_validate_json(raw)


@pytest.fixture()
def layout_b() -> LayoutDocument:
    raw = (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    return LayoutDocument.model_validate_json(raw)


@pytest.fixture()
def config() -> RuleConfig:
    return default_rule_config()


# ── 1. C03 vA passes all rules; vB fails CORRIDOR_CLEARANCE & EXIT_OBSTRUCTION

def test_c03_va_passes_all_rules(layout_a: LayoutDocument, config: RuleConfig):
    """Version A passes all current real-engine rules."""
    original_json = layout_a.model_dump_json()
    findings = run_all_rules(layout_a, config)
    assert findings
    assert all(f.status == "PASS" for f in findings), (
        f"Expected all PASS on vA, got: {[(f.finding_key, f.status) for f in findings]}"
    )
    assert layout_a.model_dump_json() == original_json


def test_c03_vb_baseline_failures(layout_b: LayoutDocument, config: RuleConfig):
    """Version B already fails CORRIDOR_CLEARANCE:CORR-01 and EXIT_OBSTRUCTION:ROUTE-01:FURN-012."""
    findings = run_all_rules(layout_b, config)
    fail_keys = {f.finding_key for f in findings if f.status == "FAIL"}
    assert "CORRIDOR_CLEARANCE:CORR-01" in fail_keys
    assert "EXIT_OBSTRUCTION:ROUTE-01:FURN-012" in fail_keys

    obstruction = next(
        f for f in findings if f.finding_key == "EXIT_OBSTRUCTION:ROUTE-01:FURN-012"
    )
    assert obstruction.rule_id == "EXIT_OBSTRUCTION"
    assert set(obstruction.affected_elements) == {"ROUTE-01", "FURN-012"}
    assert obstruction.measured_value == 0.0


# ── 2. Move FURN-012 to ROOM-02 → RESOLVED ──────────────────────────────

def test_move_furn_to_room02_resolved(layout_b: LayoutDocument, config: RuleConfig):
    """Moving FURN-012 to ROOM-02 (dx=+3) clears ROUTE-01 → RESOLVED."""
    action = ProposalAction(
        action="move_element", element_id="FURN-012", dx=3.0, dy=0.0
    )
    result = apply_proposal(layout_b, action)
    assert result.valid
    assert result.working_copy is not None

    before = run_all_rules(layout_b, config)
    after = run_all_rules(result.working_copy, config)

    # Target finding must disappear from after-failures
    before_fails = {f.finding_key for f in before if f.status == "FAIL"}
    after_fails = {f.finding_key for f in after if f.status == "FAIL"}
    assert "EXIT_OBSTRUCTION:ROUTE-01:FURN-012" in before_fails
    assert "EXIT_OBSTRUCTION:ROUTE-01:FURN-012" not in after_fails

    verification = evaluate_verification(
        target_finding_key="EXIT_OBSTRUCTION:ROUTE-01:FURN-012",
        before_findings=before,
        after_findings=after,
        working_copy_version_id=result.working_copy.layout_version_id,
    )
    assert verification.status == "RESOLVED"
    assert not verification.new_fail_keys


# ── 3. A proposal cannot place furniture across a door ────────────────────

def test_move_furn_into_door_is_rejected(layout_b: LayoutDocument):
    action = ProposalAction(
        action="move_element", element_id="FURN-012", dx=-4.0, dy=0.0
    )
    result = apply_proposal(layout_b, action)
    assert result.valid is False
    assert result.working_copy is None
    assert "DOOR-01" in (result.error or "")


# ── 4. Source layout immutability ─────────────────────────────────────────

def test_source_layout_immutability(
    layout_a: LayoutDocument, layout_b: LayoutDocument, config: RuleConfig
):
    """Running the full pipeline must not mutate Version A or Version B."""
    original_a_json = layout_a.model_dump_json()
    original_b_json = layout_b.model_dump_json()

    # Run rules on originals
    run_all_rules(layout_a, config)
    run_all_rules(layout_b, config)

    # Apply proposal
    action = ProposalAction(
        action="move_element", element_id="FURN-012", dx=3.0, dy=0.0
    )
    result = apply_proposal(layout_b, action)
    assert result.valid
    assert result.working_copy is not None

    # Run rules on working copy
    run_all_rules(result.working_copy, config)

    # Apply second proposal
    action2 = ProposalAction(
        action="move_element", element_id="FURN-012", dx=-3.0, dy=0.0
    )
    result2 = apply_proposal(layout_b, action2)
    assert result2.valid
    assert result2.working_copy is not None
    run_all_rules(result2.working_copy, config)

    # Originals must be byte-identical
    assert layout_a.model_dump_json() == original_a_json
    assert layout_b.model_dump_json() == original_b_json


# ── 5. API route integration with real engine ─────────────────────────────

def _mock_agnes(proposals: list[dict]) -> AgnesClient:
    queue = list(proposals)

    def handler(_: httpx.Request) -> httpx.Response:
        item = queue.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(item)}}
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            },
        )

    return AgnesClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "real_engine.sqlite3")
    db.init_db()
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def test_api_route_with_real_engine(isolated_env):
    """Full propose→verify loop with real rules (no get_rules_runner override)."""
    client = TestClient(app)

    # Seed project with explicit profile_version_id + layouts
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": "Real Engine C03",
            "profile_version_id": "saferev-demo-illustrative-v1",
        },
    ).json()
    project_id = proj["project_id"]

    layout_a = json.loads((FIXTURES / "c03_vA.json").read_text(encoding="utf-8-sig"))
    layout_b_raw = (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    layout_b = LayoutDocument.model_validate_json(layout_b_raw)

    assert client.post(
        f"/api/v1/projects/{project_id}/layouts",
        json={"version_label": "A", "layout_document": layout_a},
    ).status_code == 201
    assert client.post(
        f"/api/v1/projects/{project_id}/layouts",
        json={"version_label": "B", "layout_document": layout_b.model_dump(mode="json")},
    ).status_code == 201

    # Seed finding
    finding = RuleFinding(
        finding_id=uuid5(NAMESPACE_URL, "c03-real-engine"),
        finding_key="EXIT_OBSTRUCTION:ROUTE-01:FURN-012",
        rule_id="EXIT_OBSTRUCTION",
        status="FAIL",
        severity="CRITICAL",
        affected_elements=["ROUTE-01", "FURN-012"],
        measured_value=0.0,
        required_value=0.0,
        unit="m",
        pinch_point=None,
        evidence_geometry=[],
        evidence_metrics={},
        explanation="FURN-012 overlaps ROUTE-01.",
        layout_version_id=layout_b.layout_version_id,
    )
    finding_id = str(finding.finding_id)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO rule_findings(finding_id, finding_key, project_id, layout_version_id, finding_json) VALUES(?,?,?,?,?)",
            (
                finding_id,
                finding.finding_key,
                project_id,
                layout_b.layout_version_id,
                finding.model_dump_json(),
            ),
        )

    # Server-owned /api/v1/agnes/runs (real engine + 5 enabled rules)
    agnes = _mock_agnes(
        [{"action": "move_element", "element_id": "FURN-012", "dx": 3.0, "dy": 0.0}]
    )
    app.dependency_overrides[get_agnes_client] = lambda: agnes

    agnes_run = client.post(
        "/api/v1/agnes/runs",
        json={
            "layout_version_id": layout_b.layout_version_id,
            "target_finding_key": "EXIT_OBSTRUCTION:ROUTE-01:FURN-012",
            "objective": "Clear the exit route",
            "profile_version_id": "saferev-demo-illustrative-v1",
        },
    )
    assert agnes_run.status_code == 201
    run_body = agnes_run.json()
    assert run_body["profile_version_id"] == "saferev-demo-illustrative-v1"
    ver_body = run_body["result"]
    assert ver_body["verification"]["status"] == "RESOLVED"
    assert ver_body["working_copy"]["version_label"] == "WORKING_COPY"
    assert [ev["rule_id"] for ev in ver_body["before_assessment"]["rule_evaluations"]] == [
        "R01", "R02", "R03", "R04", "R07"
    ]
    assert [ev["rule_id"] for ev in ver_body["after_assessment"]["rule_evaluations"]] == [
        "R01", "R02", "R03", "R04", "R07"
    ]

    # Separate human approval action remains available
    approve = client.post(
        f"/api/v1/verifications/{ver_body['verification_id']}/approve",
        json={"decision": "APPROVED", "reviewer_note": "Cleared cleanly"},
    )
    assert approve.status_code == 201

    # Report includes both layout version IDs and persisted Agnes run history
    report = client.get(f"/api/v1/projects/{project_id}/report")
    assert report.status_code == 200
    body = report.json()
    assert body["layout_a_version_id"] == "fixture-c03-a"
    assert body["layout_b_version_id"] == approve.json()["adopted_id"] != "fixture-c03-b"
    assert all(f["status"]!="FAIL" for f in body["findings"])
    saved=client.get(f"/api/v1/projects/{project_id}/layouts").json()["layouts"]
    assert saved[-1]["parent_id"]=="fixture-c03-b"
    assert saved[-1]["layout"]["elements"]!=saved[-2]["layout"]["elements"]
    assert len(body["agnes_runs"]) == 1
