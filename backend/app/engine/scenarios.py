from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.app.engine.profiles import get_demo_profile
from backend.app.models.layout import (
    DemoScenario,
    DemoScenarioDetail,
    DemoScenarioFlow,
    LayoutDocument,
    VersionLabel,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFERRED_DEMO_RULE_IDS: tuple[str, ...] = ("R05", "R06", "R08", "R09", "R10")


@dataclass(frozen=True)
class _ScenarioSpec:
    scenario_id: str
    title: str
    description: str
    purpose: str
    supported_flow: DemoScenarioFlow
    profile_version_id: str
    layout_a_file: str | None
    layout_b_file: str
    limitations: str


_SCENARIO_SPECS: tuple[_ScenarioSpec, ...] = (
    _ScenarioSpec(
        scenario_id="c03-single-plan",
        title="Single-plan baseline review",
        description=(
            "Review one synthetic current floor plan against unit/scale validity, "
            "geometry checks, room reachability, corridor clear width, and exit-route obstruction."
        ),
        purpose=(
            "Demonstrate deterministic single-plan assessment on one plan without "
            "calling revision comparison."
        ),
        supported_flow="single_plan",
        profile_version_id="saferev-demo-illustrative-v1",
        layout_a_file=None,
        layout_b_file="fixtures/layouts/c03_vB.json",
        limitations=(
            "Synthetic floor plan only; uses illustrative unverified demo thresholds. "
            "Rules R05, R06, R08, R09, R10 are deferred. Review DXF mappings before analysis."
        ),
    ),
    _ScenarioSpec(
        scenario_id="c03-ab-revision",
        title="A/B revision comparison review",
        description=(
            "Compare an earlier passing plan (A) with a proposed plan (B) where relocated "
            "storage cabinet FURN-012 obstructs CORR-01 and ROUTE-01, while running all five enabled rules on B."
        ),
        purpose=(
            "Demonstrate revision comparison between earlier plan A and proposed plan B "
            "alongside a complete enabled-rule assessment on proposed B."
        ),
        supported_flow="ab_revision",
        profile_version_id="saferev-demo-illustrative-v1",
        layout_a_file="fixtures/layouts/c03_vA.json",
        layout_b_file="fixtures/layouts/c03_vB.json",
        limitations=(
            "Synthetic A/B revision pair only; uses illustrative unverified demo thresholds. "
            "Rules R05, R06, R08, R09, R10 are deferred. Review DXF mappings before analysis."
        ),
    ),
    _ScenarioSpec(
        scenario_id="scn-10-regression",
        title="A helpful move creates a new obstruction",
        description=(
            "A storage cabinet narrows Corridor A. Moving it clears that corridor, "
            "but places it across Route B. SafeRev must catch the new obstruction."
        ),
        purpose=(
            "Show a deterministic harmful-proposal example: one target improves, "
            "another enabled check regresses, and the candidate is not auto-approved."
        ),
        supported_flow="single_plan",
        profile_version_id="saferev-demo-illustrative-v1",
        layout_a_file=None,
        layout_b_file="fixtures/layouts/scn10_regression_b.json",
        limitations=(
            "Synthetic curated fixture. The harmful move is a seeded example, not a live Agnes response. "
            "Thresholds are illustrative and unverified; this is not a code-compliance determination."
        ),
    ),
)


def _load_layout_fixture(rel_path: str) -> LayoutDocument:
    full_path = REPO_ROOT / rel_path
    if not full_path.is_file():
        raise RuntimeError(f"Scenario fixture file not found: {rel_path}")
    try:
        raw = full_path.read_text(encoding="utf-8-sig")
        return LayoutDocument.model_validate_json(raw)
    except Exception as exc:
        raise RuntimeError(
            f"Scenario fixture '{rel_path}' failed validation: {exc}"
        ) from exc


def _build_scenario_detail(spec: _ScenarioSpec) -> DemoScenarioDetail:
    profile = get_demo_profile(spec.profile_version_id)
    if profile is None:
        raise RuntimeError(
            f"Scenario '{spec.scenario_id}' references unknown profile '{spec.profile_version_id}'"
        )

    layout_a: LayoutDocument | None = None
    fixture_files: list[str] = []
    plan_labels: list[VersionLabel] = []

    if spec.supported_flow == "ab_revision":
        if spec.layout_a_file is None:
            raise RuntimeError(
                f"Scenario '{spec.scenario_id}' uses ab_revision flow but omits layout_a_file"
            )
        layout_a = _load_layout_fixture(spec.layout_a_file)
        fixture_files.append(spec.layout_a_file)
        plan_labels.append(layout_a.version_label)
    elif spec.layout_a_file is not None:
        raise RuntimeError(
            f"Scenario '{spec.scenario_id}' uses single_plan flow and must not reference layout_a_file"
        )

    layout_b = _load_layout_fixture(spec.layout_b_file)
    fixture_files.append(spec.layout_b_file)
    plan_labels.append(layout_b.version_label)

    return DemoScenarioDetail(
        scenario_id=spec.scenario_id,
        title=spec.title,
        description=spec.description,
        purpose=spec.purpose,
        supported_flow=spec.supported_flow,
        profile_version_id=profile.profile_version_id,
        enabled_rule_ids=list(profile.enabled_rule_ids),
        deferred_rule_ids=list(DEFERRED_DEMO_RULE_IDS),
        layout_a_version_id=layout_a.layout_version_id if layout_a is not None else None,
        layout_b_version_id=layout_b.layout_version_id,
        plan_labels=plan_labels,
        limitations=spec.limitations,
        fixture_files=fixture_files,
        layout_a=layout_a,
        layout_b=layout_b,
    )


def list_demo_scenarios() -> list[DemoScenario]:
    """Load, validate, and return all curated demo scenario metadata entries."""
    scenarios: list[DemoScenario] = []
    seen_ids: set[str] = set()
    for spec in _SCENARIO_SPECS:
        if spec.scenario_id in seen_ids:
            raise RuntimeError(f"Duplicate demo scenario_id: {spec.scenario_id}")
        seen_ids.add(spec.scenario_id)
        detail = _build_scenario_detail(spec)
        scenarios.append(
            DemoScenario.model_validate(
                {
                    key: getattr(detail, key)
                    for key in DemoScenario.model_fields
                }
            )
        )
    return scenarios


def get_demo_scenario(scenario_id: str) -> DemoScenarioDetail | None:
    """Look up a single validated scenario and its fixtures by explicit scenario_id."""
    for spec in _SCENARIO_SPECS:
        if spec.scenario_id == scenario_id:
            return _build_scenario_detail(spec)
    return None
