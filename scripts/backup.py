"""Create a consistent SQLite snapshot while SafeRev is running."""

import argparse
import sqlite3
from pathlib import Path

from backend.app.db import DB_PATH, connect


def snapshot(destination: Path):
    if not DB_PATH.is_file():
        raise FileNotFoundError(DB_PATH)
    with destination.open("xb"):
        pass
    target = sqlite3.connect(destination)
    try:
        with connect() as source:
            source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed")
    finally:
        target.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    snapshot(parser.parse_args().destination)
