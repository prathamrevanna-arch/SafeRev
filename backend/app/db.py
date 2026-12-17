from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.environ.get("FIREPLAN_DB_PATH", "fireplan.sqlite3"))


@contextmanager
def connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS projects(project_id TEXT PRIMARY KEY,name TEXT NOT NULL,rule_config_json TEXT NOT NULL,profile_version_id TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS layout_versions(layout_version_id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(project_id),version_label TEXT NOT NULL CHECK(version_label IN ('A','B')),layout_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS revision_diffs(diff_id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(project_id),layout_a_version_id TEXT NOT NULL REFERENCES layout_versions(layout_version_id),layout_b_version_id TEXT NOT NULL REFERENCES layout_versions(layout_version_id),diff_json TEXT NOT NULL,impact_trace_json TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS rule_findings(finding_id TEXT PRIMARY KEY,finding_key TEXT NOT NULL,project_id TEXT NOT NULL REFERENCES projects(project_id),layout_version_id TEXT NOT NULL REFERENCES layout_versions(layout_version_id),run_id TEXT,finding_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS proposals(proposal_id TEXT PRIMARY KEY,finding_id TEXT NOT NULL REFERENCES rule_findings(finding_id),proposal_json TEXT NOT NULL,iteration INTEGER,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS verifications(verification_id TEXT PRIMARY KEY,proposal_id TEXT NOT NULL REFERENCES proposals(proposal_id),verification_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS approvals(approval_id TEXT PRIMARY KEY,verification_id TEXT NOT NULL REFERENCES verifications(verification_id),decision TEXT NOT NULL CHECK(decision IN ('APPROVED','REJECTED')),reviewer_note TEXT NOT NULL DEFAULT '',decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS analysis_runs(run_id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(project_id),layout_version_id TEXT NOT NULL REFERENCES layout_versions(layout_version_id),profile_version_id TEXT NOT NULL,outcome TEXT NOT NULL,assessment_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS rule_evaluations(evaluation_id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES analysis_runs(run_id),rule_id TEXT NOT NULL,status TEXT NOT NULL,evaluation_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS agnes_runs(run_id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(project_id),layout_version_id TEXT NOT NULL REFERENCES layout_versions(layout_version_id),profile_version_id TEXT NOT NULL,target_finding_key TEXT NOT NULL,objective TEXT NOT NULL,best_verification_id TEXT REFERENCES verifications(verification_id),total_transport_retries INTEGER NOT NULL DEFAULT 0,model TEXT,usage_json TEXT NOT NULL DEFAULT '{}',cost_status TEXT,stop_reason TEXT,response_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS agnes_run_attempts(attempt_id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES agnes_runs(run_id),attempt_number INTEGER NOT NULL,status TEXT NOT NULL,proposal_id TEXT REFERENCES proposals(proposal_id),verification_id TEXT REFERENCES verifications(verification_id),proposal_json TEXT,feedback TEXT,transport_retries INTEGER NOT NULL DEFAULT 0,after_assessment_json TEXT,verification_json TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(run_id, attempt_number));
        """)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS owners(project_id TEXT PRIMARY KEY REFERENCES projects(project_id), identity TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS owner_index ON owners(identity);
        CREATE TABLE IF NOT EXISTS quotas(bucket TEXT, window INTEGER, calls INTEGER, PRIMARY KEY(bucket,window));
        CREATE TABLE IF NOT EXISTS candidates(verification_id TEXT PRIMARY KEY REFERENCES verifications(verification_id), parent_id TEXT REFERENCES layout_versions(layout_version_id), child_id TEXT UNIQUE, adopted_id TEXT REFERENCES layout_versions(layout_version_id), engine TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS version_order ON layout_versions(project_id,version_label);
        CREATE INDEX IF NOT EXISTS runs_order ON analysis_runs(project_id,layout_version_id);
        CREATE INDEX IF NOT EXISTS decision_order ON approvals(verification_id);
        """)
        project_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(projects)")
        }
        if "profile_version_id" not in project_columns:
            db.execute("ALTER TABLE projects ADD COLUMN profile_version_id TEXT")
        finding_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(rule_findings)")
        }
        if "run_id" not in finding_columns:
            db.execute("ALTER TABLE rule_findings ADD COLUMN run_id TEXT")
        proposal_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(proposals)")
        }
        if "iteration" not in proposal_columns:
            db.execute("ALTER TABLE proposals ADD COLUMN iteration INTEGER")
        revision_diff_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(revision_diffs)")
        }
        if "impact_trace_json" not in revision_diff_columns:
            db.execute(
                "ALTER TABLE revision_diffs ADD COLUMN impact_trace_json TEXT NOT NULL DEFAULT '{}'"
            )

        # Backfill attempts from older local databases, preserving the existing
        # deterministic creation/ID ordering used in reports.
        proposal_rows = db.execute(
            "SELECT proposal_id, finding_id, iteration FROM proposals "
            "ORDER BY created_at ASC, proposal_id ASC"
        ).fetchall()
        next_iteration_by_finding: dict[str, int] = {}
        for row in proposal_rows:
            finding_id = row["finding_id"]
            next_iteration = next_iteration_by_finding.get(finding_id, 0) + 1
            next_iteration_by_finding[finding_id] = next_iteration
            if row["iteration"] is None:
                db.execute(
                    "UPDATE proposals SET iteration = ? WHERE proposal_id = ?",
                    (next_iteration, row["proposal_id"]),
                )
