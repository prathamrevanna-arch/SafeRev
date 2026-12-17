from __future__ import annotations

import json
import logging
import math
import os
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values, load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.ai.context_builder import ProposalContext
from backend.app.models.verification import ProposalAction

logger = logging.getLogger(__name__)

DEFAULT_AGNES_BASE_URL = "https://apihub.agnes-ai.com/v1"
AGNES_MODEL = "agnes-3.0-flash"
INITIAL_MAX_TOKENS = 2048
MAX_TRANSIENT_RETRIES = 2
BACKOFF_BASE_SECONDS = (1.0, 2.0)

_QUOTA_BILLING_KEYWORDS = (
    "insufficient_quota",
    "quota",
    "billing",
    "payment",
    "upgrade",
    "credit",
    "plan",
)


class AgnesError(RuntimeError):
    """Base error for Agnes 3.0 Flash client failures."""

    def __init__(self, message: str, *, transient_retries: int = 0) -> None:
        super().__init__(message)
        self.transient_retries = transient_retries


class AgnesTerminalError(AgnesError):
    """Non-retryable error (missing key, auth failure, billing, or quota exhausted)."""


class AgnesTransientError(AgnesError):
    """Transient HTTP/network error after exhausting bounded retries."""


class AgnesResponseError(AgnesError):
    """Model response could not be parsed/validated or remained truncated."""


class AgnesProposalResponse(BaseModel):
    """Validated proposal plus token/retry/cost metadata from Agnes 3.0 Flash."""

    model_config = ConfigDict(extra="forbid")

    proposal: ProposalAction
    model: str = AGNES_MODEL
    usage: dict[str, int] = Field(default_factory=dict)
    transient_retries: int = 0
    repair_attempted: bool = False
    truncation_retried: bool = False
    cost_status: str = "free_hackathon_quota"
    estimated_cost_usd: float | None = 0.0


def _redact_secret(text: str, secret: str) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def _is_quota_or_billing_error(status_code: int, body_text: str) -> bool:
    if status_code == 402:
        return True
    lower = body_text.lower()
    return any(keyword in lower for keyword in _QUOTA_BILLING_KEYWORDS)


def _extract_json_text(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


def _validate_action_usefulness(proposal: ProposalAction) -> None:
    """Validate that the proposal produces a genuine geometric change or is manual redesign."""
    if proposal.action == "move_element":
        dx = proposal.dx or 0.0
        dy = proposal.dy or 0.0
        if math.hypot(dx, dy) < 1e-4:
            raise ValueError("move_element displacement (dx, dy) cannot be zero")
    elif proposal.action == "rotate_element":
        angle = proposal.angle_deg or 0.0
        if abs(angle) < 1e-4:
            raise ValueError("rotate_element angle_deg cannot be zero")


def _build_messages(
    context: ProposalContext,
    rejected_proposal: ProposalAction | None = None,
    validation_feedback: str | None = None,
) -> list[dict[str, str]]:
    system_prompt = (
        "You are SafeRev's proposal generator. "
        "Respond with a single valid JSON object matching ProposalAction and no extra text. "
        "All coordinates and distances are in meters. In the plan coordinate frame, positive x is right and positive y is up. "
        "The layout bounds are hard limits: the complete resulting geometry must remain inside them. "
        "For any furniture or equipment move or rotation, the complete resulting shape must be covered by exactly one room or corridor polygon and must not intersect any other wall, door, exit, furniture, or equipment. "
        "A shape merely inside the outer layout bounds is not sufficient. Use the room and corridor polygons in the supplied context to choose a destination with clear space around the whole item. "
        "When clearing an obstruction from a corridor or exit route, prefer moving the item fully into a nearby room, away from doors, exits, and exit routes. "
        "For a move, calculate dx and dy from the item's current coordinates to that destination, check every resulting vertex, and leave a small clearance from the destination boundary. Make the explanation agree with the actual direction and values. "
        "Allowed actions: move_element (dx, dy), rotate_element (angle_deg), "
        "remove_element (only if movable=true), "
        "flag_for_manual_redesign. "
        'Schema: {"action": str, "element_id": str, "dx": float|null, '
        '"dy": float|null, "angle_deg": float|null, "reason": str}.'
    )
    user_payload = context.model_dump(mode="json")
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload)},
    ]
    if validation_feedback:
        if rejected_proposal is not None:
            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps(rejected_proposal.model_dump(mode="json")),
                }
            )
        messages.append(
            {
                "role": "user",
                "content": (
                    "The deterministic validator rejected that prior attempt: "
                    f"{validation_feedback}. Return a different valid proposal. "
                    "Keep the complete resulting geometry inside the layout bounds and fully inside exactly one room or corridor. "
                    "It must not intersect any other wall, door, exit, furniture, equipment, or exit route. "
                    "Use the supplied room/corridor polygons to calculate a destination that contains the entire item, with clearance from its boundary; do not put the item outside all spaces or straddling a boundary. "
                    "Do not repeat the rejected output. If no safe automatic change fits, "
                    "use flag_for_manual_redesign. Return only ProposalAction JSON."
                ),
            }
        )
    return messages


class AgnesClient:
    """Bounded httpx client for Agnes 3.0 Flash chat completions."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
        confirmed_free_quota: bool = False,
    ) -> None:
        if api_key is None:
            repo_root = Path(__file__).resolve().parents[3]
            dotenv_path = repo_root / ".env"
            if dotenv_path.exists():
                # Keep non-empty deployment environment values authoritative, but
                # fall back to the local .env when the process inherited an empty
                # AGNES_API_KEY (which load_dotenv does not overwrite by default).
                if not os.environ.get("AGNES_API_KEY", "").strip():
                    load_dotenv(dotenv_path)
                if not os.environ.get("AGNES_API_KEY", "").strip():
                    file_values = dotenv_values(dotenv_path)
                    os.environ["AGNES_API_KEY"] = str(
                        file_values.get("AGNES_API_KEY") or ""
                    ).strip()

            api_key = os.environ.get("AGNES_API_KEY", "")

        self._api_key = api_key.strip()
        raw_base = (
            base_url
            if base_url is not None
            else os.environ.get("AGNES_BASE_URL", DEFAULT_AGNES_BASE_URL)
        )
        self._base_url = raw_base.strip().rstrip("/") or DEFAULT_AGNES_BASE_URL
        self._http_client = http_client
        self._sleep = sleep_fn
        self._jitter = jitter_fn
        self.deadline = float("inf")
        self.last_usage = {}
        self._confirmed_free_quota = confirmed_free_quota

    def _post_with_transient_retries(
        self,
        client: httpx.Client,
        messages: list[dict[str, str]],
        max_tokens: int,
    ) -> tuple[dict[str, Any], int]:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": AGNES_MODEL,
            "max_tokens": max_tokens,
            "messages": messages,
        }

        retries_used = 0
        for attempt in range(MAX_TRANSIENT_RETRIES + 1):
            try:
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    raise AgnesTransientError(
                        "Review deadline exceeded", transient_retries=retries_used
                    )
                response = client.post(
                    url, headers=headers, json=payload, timeout=min(remaining, 12)
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt >= MAX_TRANSIENT_RETRIES:
                    raise AgnesTransientError(
                        f"Agnes request failed after {retries_used} retries: "
                        f"{_redact_secret(str(exc), self._api_key)}",
                        transient_retries=retries_used,
                    ) from exc
                delay = BACKOFF_BASE_SECONDS[attempt] + self._jitter(0.0, 0.25)
                retries_used += 1
                self._sleep(min(delay, max(0, self.deadline - time.monotonic())))
                continue

            status = response.status_code
            if status in (401, 403):
                raise AgnesTerminalError(
                    f"Agnes authentication/access error (HTTP {status}).",
                    transient_retries=retries_used,
                )
            if status == 402 or (
                status == 429 and _is_quota_or_billing_error(status, response.text)
            ):
                raise AgnesTerminalError(
                    f"Agnes free quota exhausted or billing required (HTTP {status}).",
                    transient_retries=retries_used,
                )
            if status == 429 or status >= 500:
                if attempt >= MAX_TRANSIENT_RETRIES:
                    raise AgnesTransientError(
                        f"Agnes transient error HTTP {status} after {retries_used} retries.",
                        transient_retries=retries_used,
                    )
                delay = BACKOFF_BASE_SECONDS[attempt] + self._jitter(0.0, 0.25)
                retries_used += 1
                self._sleep(min(delay, max(0, self.deadline - time.monotonic())))
                continue
            if status >= 400:
                summary = _redact_secret(response.text[:200], self._api_key)
                raise AgnesTerminalError(
                    f"Agnes request rejected (HTTP {status}): {summary}",
                    transient_retries=retries_used,
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise AgnesResponseError(
                    "Invalid JSON from Agnes", transient_retries=retries_used
                ) from exc
            if not isinstance(data, dict):
                raise AgnesResponseError(
                    "Invalid response envelope", transient_retries=retries_used
                )
            return data, retries_used

        raise AgnesTransientError(
            "Agnes transient retry loop exhausted.",
            transient_retries=retries_used,
        )

    def propose_fix(
        self,
        context: ProposalContext,
        *,
        rejected_proposal: ProposalAction | None = None,
        validation_feedback: str | None = None,
    ) -> AgnesProposalResponse:
        """Request one schema-valid ProposalAction from Agnes 3.0 Flash.

        Makes a single provider call (plus at most MAX_TRANSIENT_RETRIES transport retries).
        Malformed or invalid model outputs raise AgnesResponseError immediately so the
        server-owned run loop can record the visible failed proposal attempt.
        """
        if not self._api_key:
            raise AgnesTerminalError(
                "AGNES_API_KEY is not configured; cannot call Agnes 3.0 Flash."
            )

        self.last_usage = {}
        messages = _build_messages(context, rejected_proposal, validation_feedback)
        owns_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=30.0)

        try:
            data, retries = self._post_with_transient_retries(
                client, messages, INITIAL_MAX_TOKENS
            )
        finally:
            if owns_client:
                client.close()

        raw = data.get("usage")
        self.last_usage = (
            {
                k: int(n)
                for k, n in raw.items()
                if isinstance(n, (int, float)) and math.isfinite(n)
            }
            if isinstance(raw, dict)
            else {}
        )
        choices = data.get("choices") or []
        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(choices[0], dict)
            or not isinstance(choices[0].get("message", {}), dict)
        ):
            raise AgnesResponseError(
                "Agnes response missing choices[0].", transient_retries=retries
            )
        if not choices:
            raise AgnesResponseError(
                "Agnes response missing choices[0].", transient_retries=retries
            )

        choice = choices[0]
        finish_reason = choice.get("finish_reason")
        content = (choice.get("message") or {}).get("content") or ""
        usage = self.last_usage
        if finish_reason == "length":
            raise AgnesResponseError(
                f"Agnes response truncated at max_tokens={INITIAL_MAX_TOKENS}.",
                transient_retries=retries,
            )

        if not isinstance(content, str) or not content.strip():
            raise AgnesResponseError(
                "Agnes response content was empty.", transient_retries=retries
            )

        try:
            proposal = ProposalAction.model_validate_json(_extract_json_text(content))
            _validate_action_usefulness(proposal)
        except (ValidationError, ValueError, json.JSONDecodeError) as err:
            raise AgnesResponseError(
                f"Invalid ProposalAction JSON: {err}",
                transient_retries=retries,
            ) from err

        cost_status = (
            "free_hackathon_quota" if self._confirmed_free_quota else "unconfirmed"
        )
        estimated_cost = 0.0 if self._confirmed_free_quota else None

        logger.info(
            "agnes_call model=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s retries=%d cost_status=%s",
            AGNES_MODEL,
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            usage.get("total_tokens", 0),
            retries,
            cost_status,
        )

        return AgnesProposalResponse(
            proposal=proposal,
            model=AGNES_MODEL,
            usage=usage,
            transient_retries=retries,
            repair_attempted=False,
            truncation_retried=False,
            cost_status=cost_status,
            estimated_cost_usd=estimated_cost,
        )
