"""Rebuild frontend validation schemas from backend contracts."""

import json
from pathlib import Path

from backend.app.models.layout import AssessmentResult, LayoutDocument, RuleFinding
from backend.app.routers.verification import AgnesRunResponse, ApprovalRecord

if __name__ == "__main__":
    schemas = {
        model.__name__: model.model_json_schema(mode="serialization")
        for model in (
            LayoutDocument,
            RuleFinding,
            AssessmentResult,
            AgnesRunResponse,
            ApprovalRecord,
        )
    }
    Path("frontend-new/contracts/responses.json").write_text(
        json.dumps(schemas, sort_keys=True, indent=2) + "\n", encoding="utf8"
    )
