"""Saved evaluation reports. Each is a JSON file, so results can be compared in Git."""

import json
from pathlib import Path

FOLDER = Path(__file__).parent / "reports"


def save_report(name: str, report: dict) -> Path:
    FOLDER.mkdir(exist_ok=True)
    path = FOLDER / f"{name}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_reports() -> list[dict]:
    return [json.loads(path.read_text("utf-8")) for path in sorted(FOLDER.glob("*.json"))]


def load_report_file(name: str) -> dict | None:
    path = FOLDER / f"{name}.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else None
