import json
import logging
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest

import backend.app.ai.agnes_client as agnes_client_module
from backend.app.ai.agnes_client import (
    AGNES_MODEL,
    AgnesClient,
    AgnesResponseError,
    AgnesTerminalError,
    AgnesTransientError,
)
from backend.app.ai.context_builder import build_proposal_context
from backend.app.models.layout import LayoutDocument, RuleFinding
from backend.tests.mocks import default_rule_config

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "layouts"


def test_blank_process_key_falls_back_to_repository_env(monkeypatch):
    monkeypatch.setenv("AGNES_API_KEY", "  ")
    # CI checkouts intentionally do not contain a repository .env. Simulate
    # the local file being present so this test exercises the fallback path
    # without depending on the developer machine's files.
    monkeypatch.setattr(
        agnes_client_module.Path,
        "exists",
        lambda self: self.name == ".env",
    )
    monkeypatch.setattr(
        agnes_client_module,
        "dotenv_values",
        lambda _path: {"AGNES_API_KEY": "local-test-key"},
    )

    client = AgnesClient()

    assert client._api_key == "local-test-key"


def _sample_context():
    layout = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    finding = RuleFinding(
        finding_id=uuid5(NAMESPACE_URL, "c03-obstruction"),
        finding_key="EXIT_OBSTRUCTION:ROUTE-01:FURN-012",
        rule_id="EXIT_OBSTRUCTION",
        status="FAIL",
        severity="CRITICAL",
        affected_elements=["ROUTE-01", "FURN-012"],
        measured_value=0.0,
        required_value=0.0,
        unit="m",
        pinch_point=(8.75, 2.0),
        evidence_geometry=[],
        evidence_metrics={},
        explanation="FURN-012 overlaps ROUTE-01.",
        layout_version_id="fixture-c03-b",
    )
    return build_proposal_context(layout, finding, default_rule_config())


def _ok_response(content: str, finish_reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "finish_reason": finish_reason,
                    "message": {"content": content},
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155},
        },
    )


def test_agnes_client_success_and_free_quota_logging(caplog):
    seen_models: list[str] = []
    seen_max_tokens: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_models.append(body["model"])
        seen_max_tokens.append(body["max_tokens"])
        system_message = body["messages"][0]["content"]
        assert "covered by exactly one room or corridor polygon" in system_message
        assert "calculate dx and dy from the item's current coordinates" in system_message
        assert request.headers["Authorization"] == "Bearer secret-key-xyz"
        return _ok_response(
            json.dumps(
                {
                    "action": "move_element",
                    "element_id": "FURN-012",
                    "dx": 3.0,
                    "dy": 0.0,
                    "reason": "Move cabinet into ROOM-02",
                }
            )
        )

    caplog.set_level(logging.INFO)
    client = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = client.propose_fix(_sample_context())

    assert seen_models == [AGNES_MODEL]
    assert seen_max_tokens == [2048]
    assert result.proposal.action == "move_element"
    assert result.proposal.dx == 3.0
    assert result.cost_status == "free_hackathon_quota"
    assert result.estimated_cost_usd == 0.0
    assert result.usage["total_tokens"] == 155
    assert "secret-key-xyz" not in caplog.text


def test_agnes_client_rejects_malformed_or_truncated_without_hidden_repair():
    calls = 0

    def handler_bad(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok_response("{not valid json")

    client = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler_bad)),
    )
    with pytest.raises(AgnesResponseError, match="Invalid ProposalAction JSON"):
        client.propose_fix(_sample_context())
    assert calls == 1  # Corrective call happens as a visible proposal attempt in run_agnes_cycle

    trunc_calls = 0

    def handler_trunc(_: httpx.Request) -> httpx.Response:
        nonlocal trunc_calls
        trunc_calls += 1
        return _ok_response('{"action": "move_ele', finish_reason="length")

    trunc_client = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler_trunc)),
    )
    with pytest.raises(AgnesResponseError, match="truncated"):
        trunc_client.propose_fix(_sample_context())
    assert trunc_calls == 1


def test_agnes_client_transient_429_5xx_timeout_caps_at_two_retries():
    calls = 0
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("timed out")
        if calls == 2:
            return httpx.Response(429, text="rate limit exceeded")
        return _ok_response(
            json.dumps(
                {
                    "action": "flag_for_manual_redesign",
                    "element_id": "FURN-012",
                    "reason": "Manual review",
                }
            )
        )

    client = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=sleeps.append,
        jitter_fn=lambda _a, _b: 0.1,
    )
    result = client.propose_fix(_sample_context())

    assert calls == 3
    assert result.transient_retries == 2
    assert sleeps == [1.1, 2.1]

    # Exhausting 2 retries (initial call + 2 retries = 3 calls total) raises AgnesTransientError
    exhausted_calls = 0

    def always_502(_: httpx.Request) -> httpx.Response:
        nonlocal exhausted_calls
        exhausted_calls += 1
        return httpx.Response(502, text="bad gateway")

    exhausted = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(always_502)),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(AgnesTransientError) as exc_info:
        exhausted.propose_fix(_sample_context())
    assert exhausted_calls == 3
    assert exc_info.value.transient_retries == 2


def test_agnes_client_terminal_auth_and_quota_errors_and_redaction():
    calls = 0

    def quota_handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, text="insufficient_quota for free plan")

    quota_client = AgnesClient(
        api_key="super-secret-key",
        http_client=httpx.Client(transport=httpx.MockTransport(quota_handler)),
    )
    with pytest.raises(AgnesTerminalError, match="quota"):
        quota_client.propose_fix(_sample_context())
    assert calls == 1  # No retries on terminal quota error

    def auth_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="invalid key super-secret-key")

    auth_client = AgnesClient(
        api_key="super-secret-key",
        http_client=httpx.Client(transport=httpx.MockTransport(auth_handler)),
    )
    with pytest.raises(AgnesTerminalError) as exc_info:
        auth_client.propose_fix(_sample_context())
    assert "super-secret-key" not in str(exc_info.value)


def test_agnes_client_rejects_zero_displacement_without_synthesized_fallback():
    calls = 0

    def handler_zero(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok_response(
            json.dumps(
                {
                    "action": "move_element",
                    "element_id": "FURN-012",
                    "dx": 0.0,
                    "dy": 0.0,
                    "reason": "No-op zero move",
                }
            )
        )

    client = AgnesClient(
        api_key="secret-key-xyz",confirmed_free_quota=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler_zero)),
    )
    with pytest.raises(AgnesResponseError, match="cannot be zero"):
        client.propose_fix(_sample_context())
    assert calls == 1
