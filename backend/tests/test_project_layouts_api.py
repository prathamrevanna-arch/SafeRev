import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import db
from backend.app.main import app

ROOT = Path(__file__).resolve().parents[2]


def test_saved_projects_and_their_layouts_can_be_reopened(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "layouts.sqlite3")
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Reopen"}).json()
        url = f"/api/v1/projects/{project['project_id']}/layouts"
        assert client.get(url).json()["layouts"] == []

        for label in ("A", "B"):
            document = json.loads(
                (ROOT / f"fixtures/layouts/c03_v{label}.json").read_text(
                    encoding="utf-8-sig"
                )
            )
            response = client.post(
                url, json={"version_label": label, "layout_document": document}
            )
            assert response.status_code == 201

        saved = client.get(url).json()["layouts"]
        assert [item["version_label"] for item in saved] == ["A", "B"]
        assert all(item["layout"]["elements"] for item in saved)
        assert client.get("/api/v1/projects/missing/layouts").status_code == 404
