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
import os
import threading
import re
from pathlib import Path

ROOT = Path(__file__).parent
_DEFAULT_CLIENTS = ROOT / "clients"
_local = threading.local()


def clients_root() -> Path:
    """Folder that holds every client. On the public demo each browser session gets its own folder
    (set by the app with use_clients_root); pipeline scripts get it from ONBOARDING_CLIENTS_DIR."""
    return (getattr(_local, "root", None) or Path(os.environ.get("ONBOARDING_CLIENTS_DIR") or _DEFAULT_CLIENTS))


def use_clients_root(path) -> None:
    """Point this session (this thread) at its own clients folder."""
    _local.root = Path(path)
    _local.root.mkdir(parents=True, exist_ok=True)
DEFAULT_CLIENT = "Retail client demo"
FIELD_TYPES = ["text", "number", "phone", "true/false", "date"]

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

# Core fields the agent's logic depends on (matching, event linking, consent, traceability).
# They can't be edited, hidden or renamed in the app.
LOCKED = {
    "profile_id": "assigned by the agent; events link to people through it",
    "email": "main matching key for people and events",
    "alternate_emails": "keeps the emails that lose when records merge",
    "phone": "matching key, and links events when there's no email",
    "first_name": "used to tell duplicates from family members",
    "last_name": "used to find possible duplicates",
    "birth_date": "used to tell duplicates from family members",
    "source_ids": "traces every profile back to the client's original records",
    "marketing_opt_in": "consent: decides who can be messaged",
    "event_id": "unique ID for each event",
    "event_timestamp": "used to hold back future-dated events",
}

# Core fields with a fixed list of allowed values (editable per client)
DEFAULT_VALUES = {
    "lifecycle_status": ["lead", "active", "churned"],
    "event_type": ["page_view", "purchase", "email_open", "support_ticket", "login", "appointment"],
    "channel": ["web", "email", "app", "support"],
}

# Shared core fields added in the app (for every client) live here
def shared_core_file() -> Path:
    """Core fields added for all clients. Lives with the clients, so each demo session has its own."""
    return clients_root() / "core_fields.json"

# Industry templates: templates/<key>.json = core settings + industry fields
TEMPLATES_DIR = ROOT / "templates"
DATASET_TEMPLATE = {"retail": "retail", "adtech": "adtech", "edtech": "edtech", "health": "health"}


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------
def active_client() -> str:
    try:
        name = (clients_root() / "active.txt").read_text().strip()
        return name or DEFAULT_CLIENT
    except FileNotFoundError:
        return DEFAULT_CLIENT


def clean_client_name(name: str) -> str:
    """Client names become folder names, so characters like / can't be allowed to create sub-folders."""
    name = re.sub(r'[\\/:*?"<>|]+', "-", name)
    return re.sub(r"\s+", " ", name).strip(" .-") or DEFAULT_CLIENT


def set_active_client(name: str) -> None:
    name = clean_client_name(name)
    clients_root().mkdir(parents=True, exist_ok=True)
    (clients_root() / "active.txt").write_text(name)
    client_dir(name)


def client_dir(name: str = None) -> Path:
    d = clients_root() / clean_client_name(name or active_client())
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_clients() -> list:
    names = sorted(p.name for p in clients_root().iterdir() if p.is_dir()) if clients_root().exists() else []
    return [DEFAULT_CLIENT] + [n for n in names if n != DEFAULT_CLIENT]


# ---------------------------------------------------------------------------
# Custom fields
# ---------------------------------------------------------------------------
def _load_client_schema(name: str = None) -> dict:
    try:
        return json.loads((client_dir(name) / "schema.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_client_schema(data: dict, name: str = None) -> None:
    (client_dir(name) / "schema.json").write_text(json.dumps(data, indent=2))


def load_custom(name: str = None) -> list:
    return _load_client_schema(name).get("fields", [])


def save_custom(fields: list, name: str = None) -> None:
    data = _load_client_schema(name)
    data["fields"] = fields
    _save_client_schema(data, name)


# ---------------------------------------------------------------------------
# Core field settings
#   per client (clients/<client>/schema.json -> "core"): descriptions, allowed values, not-used fields
#   shared (core_fields.json): extra core fields added in the app for every client
# ---------------------------------------------------------------------------
def load_core_settings(name: str = None) -> dict:
    core = _load_client_schema(name).get("core", {})
    return {"descriptions": core.get("descriptions", {}), "allowed": core.get("allowed", {}),
            "unused": core.get("unused", []), "value_map": core.get("value_map", {}),
            "renames": core.get("renames", {})}


def output_names(name: str = None) -> dict:
    """Core fields this client renamed: {core name: name used in the exported files}."""
    # Renames only change the exported column header, so locked fields can be renamed too
    return {k: v for k, v in load_core_settings(name)["renames"].items() if v}


# ---------------------------------------------------------------------------
# Industry templates
# ---------------------------------------------------------------------------
def list_templates() -> list:
    """[(key, template)] sorted for display."""
    found = []
    for f in sorted(TEMPLATES_DIR.glob("*.json")) if TEMPLATES_DIR.exists() else []:
        try:
            found.append((f.stem, json.loads(f.read_text())))
        except json.JSONDecodeError:
            continue
    return sorted(found, key=lambda kv: kv[1].get("order", 99))


def load_template(key: str) -> dict:
    try:
        return json.loads((TEMPLATES_DIR / f"{key}.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"name": "General", "core": {}, "fields": []}


def recommend_template(columns: list) -> tuple:
    """Pick the industry template that best fits a client's data, from its file and column names.
    columns: ["file.csv::Column", ...]. Returns (template key, [file and column names that matched])."""
    files = list(dict.fromkeys(c.partition("::")[0] for c in columns))
    best, best_hits = "general", []
    for key, t in list_templates():
        sig = t.get("signals", [])
        if not sig:
            continue
        hit_files = [f for f in files if any(x in f.rsplit(".", 1)[0].lower() for x in sig)]
        hit_cols = [c.partition("::")[2] for c in columns if any(x in c.partition("::")[2].lower() for x in sig)]
        hits = list(dict.fromkeys(hit_files + hit_cols))
        if len(hits) > len(best_hits):
            best, best_hits = key, hits
    return (best, best_hits) if len(best_hits) >= 2 else ("general", [])


def client_template(name: str = None) -> str:
    return _load_client_schema(name).get("template", "")


def _template_result(key: str, data: dict) -> tuple:
    """What a client's core settings and fields look like right after applying template `key`."""
    t = load_template(key)
    core = t.get("core", {})
    new_core = {"descriptions": dict(core.get("descriptions", {})), "allowed": dict(core.get("allowed", {})),
                "unused": list(core.get("unused", [])), "value_map": dict(core.get("value_map", {}))}
    own_all = [f for f in data.get("fields", []) if not f.get("template")]
    # a field the client already made for the same source column wins over the template's
    # (e.g. their "store_location" from column "store" covers the template's "store_id")
    own_cols = {clean_field_name(m.group(1)) for f in own_all
                if (m := re.search(r"column (.+)$", f.get("description", "")))}
    template_fields = [{**f, "template": key} for f in t.get("fields", [])
                       if not ({clean_field_name(a) for a in f.get("aliases", [])} & own_cols)]
    names = {f["name"] for f in template_fields}
    own = [f for f in own_all if f["name"] not in names]
    return new_core, template_fields + own


def apply_template(key: str, name: str = None) -> None:
    """Set a client's industry template: its core settings and industry fields replace the previous
    template's; fields the client added itself are kept."""
    data = _load_client_schema(name)
    data["template"] = key
    data["core"], data["fields"] = _template_result(key, data)
    _save_client_schema(data, name)


def template_modified(name: str = None) -> bool:
    """True if the client changed anything that Reset Template would undo
    (core field edits, renames, or template fields)."""
    data = _load_client_schema(name)
    key = data.get("template")
    if not key:
        return False
    core, fields = _template_result(key, data)
    norm = lambda c: {"descriptions": c.get("descriptions", {}), "allowed": c.get("allowed", {}),
                      "unused": sorted(c.get("unused", [])), "value_map": c.get("value_map", {}),
                      "renames": {k: v for k, v in c.get("renames", {}).items() if v}}
    if norm(data.get("core", {})) != norm(core):
        return True
    tpl = lambda fs: sorted(json.dumps(f, sort_keys=True) for f in fs if f.get("template"))
    return tpl(data.get("fields", [])) != tpl(fields)


def save_core_settings(settings: dict, name: str = None) -> None:
    data = _load_client_schema(name)
    data["core"] = settings
    _save_client_schema(data, name)


def load_shared_core() -> list:
    try:
        return json.loads(shared_core_file().read_text()).get("fields", [])
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_shared_core(fields: list) -> None:
    shared_core_file().parent.mkdir(parents=True, exist_ok=True)
    shared_core_file().write_text(json.dumps({"fields": fields}, indent=2))


def all_core_names() -> set:
    return CORE_NAMES | {f["name"] for f in load_shared_core()}


def allowed_values(name: str = None) -> dict:
    """The allowed values for each fixed-list core field, with this client's changes applied."""
    custom = load_core_settings(name)["allowed"]
    return {f: custom.get(f) or list(v) for f, v in DEFAULT_VALUES.items()}


def unused_fields(name: str = None) -> set:
    return set(load_core_settings(name)["unused"]) - set(LOCKED)


def add_shared_core(name, table, ftype, description="") -> str:
    name = clean_field_name(name)
    if not name:
        return "Give the field a name."
    if name in all_core_names():
        return f"'{name}' is already a core field."
    for client in list_clients():
        if any(f["name"] == name for f in load_custom(client)):
            return f"'{name}' is already a custom field for {client}. Pick a different name."
    if table not in ("profiles", "events") or ftype not in FIELD_TYPES:
        return "Pick a table and a type."
    fields = load_shared_core()
    fields.append({"name": name, "table": table, "type": ftype, "description": description.strip(), "shared": True})
    save_shared_core(fields)
    return ""


def remove_shared_core(name: str) -> None:
    save_shared_core([f for f in load_shared_core() if f["name"] != name])


def clean_field_name(text: str) -> str:
    """'Ticket Category' -> 'ticket_category' (lowercase letters, digits and underscores)."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.strip().lower())).strip("_")


def add_custom(name, table, ftype, description="", client=None) -> str:
    """Add a custom field; returns an error message, or '' on success."""
    name = clean_field_name(name)
    fields = load_custom(client)
    if not name:
        return "Give the field a name."
    if name in all_core_names():
        return f"'{name}' is a core field. Pick a different name."
    if any(f["name"] == name for f in fields):
        return f"'{name}' already exists for this client."
    if table not in ("profiles", "events") or ftype not in FIELD_TYPES:
        return "Pick a table and a type."
    fields.append({"name": name, "table": table, "type": ftype, "description": description.strip()})
    save_custom(fields, client)
    return ""


# Common other names for core fields, so a new custom field doesn't quietly duplicate one
CORE_ALIASES = {
    "postal_code": ["zip", "zipcode", "zip_code", "postcode", "postal", "zip5"],
    "email": ["mail", "email_address", "e_mail", "emailaddress"],
    "phone": ["phone_number", "mobile", "cell", "cell_phone", "tel", "telephone"],
    "first_name": ["fname", "firstname", "given_name", "first"],
    "last_name": ["lname", "lastname", "surname", "family_name", "last"],
    "birth_date": ["dob", "birthday", "date_of_birth", "birthdate"],
    "created_at": ["signup_date", "created", "join_date", "created_date", "date_created"],
    "revenue": ["amount", "total", "order_total", "sale_amount", "order_value"],
    "event_timestamp": ["timestamp", "event_time", "event_date", "occurred_at"],
    "event_type": ["action", "activity_type", "type"],
    "lifecycle_status": ["status", "customer_status", "stage"],
    "marketing_opt_in": ["opt_in", "optin", "consent", "email_consent", "subscribed"],
    "state": ["province", "region"],
    "city": ["town"],
    "channel": ["source_channel", "medium"],
}


def similar_fields(name: str, client=None) -> list:
    """Existing fields (core or this client's custom) that a proposed new field name looks like."""
    import difflib
    name = clean_field_name(name)
    if not name:
        return []
    existing = list(CORE_NAMES) + [f["name"] for f in load_custom(client)]
    hits = [core for core, alts in CORE_ALIASES.items() if name in alts]
    hits += difflib.get_close_matches(name, existing, n=3, cutoff=0.75)
    return list(dict.fromkeys(h for h in hits if h != name))


def remove_custom(name: str, client=None) -> None:
    save_custom([f for f in load_custom(client) if f["name"] != name], client)


# ---------------------------------------------------------------------------
# The schema the pipeline uses: core + this client's custom fields
# ---------------------------------------------------------------------------
def core_description(field: str, client: str = None) -> str:
    """A core field's description with this client's edits and allowed values applied."""
    settings = load_core_settings(client)
    base = {**CORE_PROFILES, **CORE_EVENTS}.get(field, "")
    desc = settings["descriptions"].get(field) or base
    if field in DEFAULT_VALUES and field in settings["allowed"]:
        desc = desc.split("(")[0].split(";")[0].strip()
        desc = re.sub(r"^One of:.*$", "", desc).strip() or {"lifecycle_status": "Customer status",
                                                             "event_type": "Type of action in snake_case",
                                                             "channel": "Channel"}[field]
        desc += "; one of: " + ", ".join(settings["allowed"][field])
    return desc


def build(client: str = None):
    """Core (minus fields marked not used) + shared core fields + this client's custom fields.
    The 4th value is the list of extra (non-built-in) fields the pipeline must carry: shared core
    fields (flag "shared") and this client's custom fields."""
    unused = unused_fields(client)
    profiles = {k: core_description(k, client) for k in CORE_PROFILES if k not in unused}
    events = {k: core_description(k, client) for k in CORE_EVENTS if k not in unused}
    shared = load_shared_core()
    for f in shared:
        (profiles if f["table"] == "profiles" else events)[f["name"]] = \
            f"({f['type']} field) {f.get('description', '')}".strip()
    custom = load_custom(client)
    for f in custom:
        desc = f"(custom {f['type']} field for this client) {f.get('description', '')}".strip()
        (profiles if f["table"] == "profiles" else events)[f["name"]] = desc
    allowed = list(profiles) + [e for e in events if e not in profiles] + list(SPECIAL_TARGETS)
    return profiles, events, allowed, shared + custom


PROFILES, EVENTS, ALLOWED_TARGETS, CUSTOM_FIELDS = build()
