"""
Target schema for the Data Onboarding Agent: a fixed CORE plus per-client CUSTOM fields.

Core fields are the same for every client: matching, consent and reporting depend on them,
so they can't be renamed or removed. Each client can ADD custom fields on top (e.g. a ticket
category or a device type) without touching the core.

Grain:
  profiles = one row per unique person
  events   = one row per action by one person

Per-client files live in clients/<client>/:
  schema.json   {"fields": [{"name": "ticket_category", "table": "events", "type": "text",
                             "description": "Topic of the support ticket"}]}
  reviews.json  that client's human review decisions (see review_store.py)
clients/active.txt names the client currently being onboarded.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
CLIENTS = ROOT / "clients"
DEFAULT_CLIENT = "Retail demo"
FIELD_TYPES = ["text", "number", "true/false", "date"]

CORE_PROFILES = {
    "profile_id": "Unique ID per person, assigned by the agent AFTER merging duplicates (never taken from a source)",
    "email": "Lowercase, valid format; main match key (the address the person uses most)",
    "alternate_emails": "Other emails seen for this person (from merged records or support tickets), separated by |",
    "phone": "E.164 format, e.g. +12125551234",
    "first_name": "Trimmed, title case",
    "last_name": "Trimmed, title case",
    "birth_date": "YYYY-MM-DD; sensitive",
    "city": "Title case",
    "state": "2-letter code, e.g. NY",
    "postal_code": "5 digits as text, keep leading zeros",
    "lifecycle_status": "One of: lead, active, churned (e.g. prospect/applicant = lead; enrolled/current = active; withdrawn/inactive/former = churned)",
    "marketing_opt_in": "true / false (consent)",
    "created_at": "When the person was first created, ISO 8601 UTC",
    "source_ids": "Original record IDs from each source system, kept for traceability",
}

CORE_EVENTS = {
    "event_id": "Unique ID per action",
    "event_type": "Type of action in snake_case; standard values include page_view, purchase, email_open, support_ticket, login, appointment",
    "event_timestamp": "When the action happened, ISO 8601 UTC, not in the future",
    "revenue": "USD decimal, 2 places, only on purchases",
    "channel": "One of: web, email, app, support",
}

SPECIAL_TARGETS = {
    "split:first_name,last_name": "A full-name column ('First Last' or 'Last, First') that must be split into first_name and last_name",
    "person_ref": "On an events file: an ID that points to a person record in another file (e.g. student_id or MRN on an activity row); used to link the event to that person",
    "email_sha256": "On an events file: a SHA-256 hash of a person's lowercase email, used to link the event to that person without the raw email (common in ad tech)",
    "ignore": "Not needed in the target schema (keep out of the load)",
}

CORE_NAMES = set(CORE_PROFILES) | set(CORE_EVENTS) | set(SPECIAL_TARGETS)


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------
def active_client() -> str:
    try:
        name = (CLIENTS / "active.txt").read_text().strip()
        return name or DEFAULT_CLIENT
    except FileNotFoundError:
        return DEFAULT_CLIENT


def clean_client_name(name: str) -> str:
    """Client names become folder names, so characters like / can't be allowed to create sub-folders."""
    name = re.sub(r'[\\/:*?"<>|]+', "-", name)
    return re.sub(r"\s+", " ", name).strip(" .-") or DEFAULT_CLIENT


def set_active_client(name: str) -> None:
    name = clean_client_name(name)
    CLIENTS.mkdir(exist_ok=True)
    (CLIENTS / "active.txt").write_text(name)
    client_dir(name)


def client_dir(name: str = None) -> Path:
    d = CLIENTS / clean_client_name(name or active_client())
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_clients() -> list:
    names = sorted(p.name for p in CLIENTS.iterdir() if p.is_dir()) if CLIENTS.exists() else []
    return [DEFAULT_CLIENT] + [n for n in names if n != DEFAULT_CLIENT]


# ---------------------------------------------------------------------------
# Custom fields
# ---------------------------------------------------------------------------
def load_custom(name: str = None) -> list:
    try:
        return json.loads((client_dir(name) / "schema.json").read_text()).get("fields", [])
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_custom(fields: list, name: str = None) -> None:
    (client_dir(name) / "schema.json").write_text(json.dumps({"fields": fields}, indent=2))


def clean_field_name(text: str) -> str:
    """'Ticket Category' -> 'ticket_category' (lowercase letters, digits and underscores)."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.strip().lower())).strip("_")


def add_custom(name, table, ftype, description="", client=None) -> str:
    """Add a custom field; returns an error message, or '' on success."""
    name = clean_field_name(name)
    fields = load_custom(client)
    if not name:
        return "Give the field a name."
    if name in CORE_NAMES:
        return f"'{name}' is a core field. Pick a different name."
    if any(f["name"] == name for f in fields):
        return f"'{name}' already exists for this client."
    if table not in ("profiles", "events") or ftype not in FIELD_TYPES:
        return "Pick a table and a type."
    fields.append({"name": name, "table": table, "type": ftype, "description": description.strip()})
    save_custom(fields, client)
    return ""


def remove_custom(name: str, client=None) -> None:
    save_custom([f for f in load_custom(client) if f["name"] != name], client)


# ---------------------------------------------------------------------------
# The schema the pipeline uses: core + this client's custom fields
# ---------------------------------------------------------------------------
def build(client: str = None):
    custom = load_custom(client)
    profiles, events = dict(CORE_PROFILES), dict(CORE_EVENTS)
    for f in custom:
        desc = f"(custom {f['type']} field for this client) {f.get('description', '')}".strip()
        (profiles if f["table"] == "profiles" else events)[f["name"]] = desc
    allowed = list(profiles) + [e for e in events if e not in profiles] + list(SPECIAL_TARGETS)
    return profiles, events, allowed, custom


PROFILES, EVENTS, ALLOWED_TARGETS, CUSTOM_FIELDS = build()
