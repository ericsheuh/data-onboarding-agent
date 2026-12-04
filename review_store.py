"""
Human review decisions for the active client, saved so they survive re-runs.

The app writes here when a person decides something. The pipeline reads it:
  - mapper.py applies column decisions (approve, or change the target field)
  - match.py applies duplicate-pair decisions (merge or keep separate)

Each client has its own file: clients/<client>/reviews.json
{
  "mappings": {"crm_contacts.csv::Field_7": {"target": "postal_code"}},
  "pairs":    {"C-10149|C-10508": "merge"}
}
"""

import json
from pathlib import Path

import schema


def path() -> Path:
    return schema.client_dir() / "reviews.json"


def load() -> dict:
    try:
        data = json.loads(path().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data.setdefault("mappings", {})
    data.setdefault("pairs", {})
    return data


def save(data: dict) -> None:
    path().write_text(json.dumps(data, indent=2))


def clear() -> None:
    save({"mappings": {}, "pairs": {}})
