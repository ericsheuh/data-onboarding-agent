"""
Phase 3a - Quality checks and standardizing (Python only, no AI).

Takes the messy files plus the approved mapping from Phase 2 and, for every row:
  - converts each value to the target format (dates, phones, states, ZIPs, codes, money)
  - logs every problem it finds: which row, which column, what was wrong, what was done

Rules are deterministic on purpose: "is this a valid date?" has one right answer,
so it doesn't need a language model. Claude writes the report on top of this (report.py).

Outputs (in staged/):
  profiles_staged.csv   one row per CRM record, cleaned (duplicates NOT merged yet - Phase 4)
  events_staged.csv     web + support events, cleaned, with invalid events removed
  issues.csv            one row per problem found
  issue_summary.csv     problems grouped by check, with counts and examples
"""

import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
MESSY = ROOT / "data" / "messy"
OUT = ROOT / "staged"
OUT.mkdir(exist_ok=True)
NOW = datetime(2026, 12, 3, 23, 59, tzinfo=timezone.utc)  # "today" for the future-date check

from schema import CUSTOM_FIELDS

CUSTOM = {f["name"]: f for f in CUSTOM_FIELDS}  # this client's custom fields
OPT_IN_YES = {"y", "yes", "1", "true"}
OPT_IN_NO = {"n", "no", "0", "false"}


def clean_custom(raw, ftype):
    """Light, safe cleaning for client-specific fields: trim, and parse numbers / yes-no."""
    v = str(raw).strip()
    if v == "":
        return None
    if ftype == "number":
        try:
            return float(v.replace("$", "").replace(",", ""))
        except ValueError:
            return None
    if ftype == "true/false":
        low = v.lower()
        return True if low in OPT_IN_YES else False if low in OPT_IN_NO else None
    return v


def custom_values(row, cmap, table):
    """{custom_field: cleaned value} for the custom fields this file maps to."""
    return {f: clean_custom(row[col], CUSTOM[f]["type"]) for f, col in cmap.items()
            if f in CUSTOM and CUSTOM[f]["table"] == table}


# Mapping from Phase 2 (assumes the review queue was approved by a person)
mapping = pd.read_csv(ROOT / "mappings" / "proposed_mapping.csv")

# ---------------------------------------------------------------------------
# Value translation tables. Claude listed these in Phase 2's value_issues;
# a person confirmed them (e.g. that "1" means Active) before they became rules.
# ---------------------------------------------------------------------------
STATUS_MAP = {"active": "active", "a": "active", "1": "active", "lead": "lead", "former": "churned"}
EVENT_MAP = {"pageview": "page_view", "email_opened": "email_open", "order_completed": "purchase"}
STATES = {"new york": "NY", "new jersey": "NJ", "massachusetts": "MA", "connecticut": "CT",
          "california": "CA", "texas": "TX", "illinois": "IL", "florida": "FL",
          "washington": "WA", "georgia": "GA"}
VALID_STATES = set(STATES.values())
COMMON_DOMAIN_TYPOS = {"gmial.com": "gmail.com", "gamil.com": "gmail.com", "yaho.com": "yahoo.com",
                       "outlok.com": "outlook.com"}

# Severity and plain-English description for each check
CHECKS = {
    "email_missing": ("high", "Email is blank, so the record can't be matched by email"),
    "email_invalid": ("medium", "Email is not a valid address"),
    "email_case": ("low", "Email had uppercase letters (lowercased)"),
    "phone_format": ("medium", "Phone number not in E.164 format (converted)"),
    "phone_invalid": ("medium", "Phone number doesn't have 10 digits"),
    "date_format": ("high", "Date/time not in ISO 8601 (converted)"),
    "date_invalid": ("high", "Date/time could not be read"),
    "state_format": ("low", "State not a 2-letter uppercase code (converted)"),
    "state_invalid": ("medium", "State not recognized"),
    "zip_leading_zero": ("low", "ZIP code lost its leading zero (padded to 5 digits)"),
    "zip_invalid": ("medium", "ZIP code not 5 digits"),
    "status_code": ("medium", "Status code translated to lifecycle value"),
    "status_unknown": ("medium", "Status code not recognized"),
    "opt_in_code": ("medium", "Opt-in encoded as text/number (converted to true/false)"),
    "opt_in_blank": ("high", "Opt-in is blank: consent unknown, NOT assumed"),
    "revenue_text": ("high", "Revenue stored as text with $ and commas (converted to number)"),
    "revenue_negative": ("medium", "Negative purchase amount with no refund flag (event held back)"),
    "timestamp_future": ("medium", "Event timestamp is in the future (event held back)"),
    "event_type_code": ("low", "Event name translated to standard event type"),
    "event_unmatched": ("medium", "Event email matches no CRM record"),
    "sensitive_in_notes": ("high", "Free-text notes contain personal data (date of birth / phone)"),
}

issues = []


def log(file, source_id, column, check, raw, action=""):
    sev, desc = CHECKS[check]
    issues.append({"source_file": file, "source_id": source_id, "column": column, "check": check,
                   "severity": sev, "description": desc, "raw_value": raw, "action": action})


# ---------------------------------------------------------------------------
# Standardizers: each returns the clean value (or None) and logs what it found
# ---------------------------------------------------------------------------
EMAIL_RX = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")


def clean_email(raw, file, sid, col):
    if raw.strip() == "":
        log(file, sid, col, "email_missing", raw)
        return None
    email = raw.strip().lower()
    if email != raw.strip():
        log(file, sid, col, "email_case", raw, "lowercased")
    if not EMAIL_RX.match(email):
        log(file, sid, col, "email_invalid", raw, "set to blank; ask customer")
        return None
    domain = email.split("@")[1]
    if domain in COMMON_DOMAIN_TYPOS:
        log(file, sid, col, "email_invalid", raw, f"likely typo for {COMMON_DOMAIN_TYPOS[domain]}; ask customer")
        return None
    return email


def clean_phone(raw, file, sid, col):
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        log(file, sid, col, "phone_invalid", raw)
        return None
    e164 = "+1" + digits
    if raw != e164:
        log(file, sid, col, "phone_format", raw, "converted to E.164")
    return e164


def clean_datetime(raw, fmt, file, sid, col, date_only=False):
    """fmt = a strptime format, or 'epoch'. Source times are assumed to be UTC."""
    try:
        if fmt == "epoch":
            dt = datetime.fromtimestamp(int(raw), tz=timezone.utc)
        else:
            dt = datetime.strptime(raw.strip(), fmt).replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        log(file, sid, col, "date_invalid", raw)
        return None, None
    out = dt.strftime("%Y-%m-%d") if date_only else dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if raw != out:
        log(file, sid, col, "date_format", raw, "converted to ISO 8601 (assumed UTC)")
    return out, dt


def clean_state(raw, file, sid, col):
    s = raw.strip()
    code = s.upper() if s.upper() in VALID_STATES else STATES.get(s.lower())
    if code is None:
        log(file, sid, col, "state_invalid", raw)
        return None
    if code != s:
        log(file, sid, col, "state_format", raw, f"converted to {code}")
    return code


def clean_zip(raw, file, sid, col):
    z = raw.strip()
    if z.isdigit() and len(z) == 4:
        log(file, sid, col, "zip_leading_zero", raw, "padded to 0" + z)
        return "0" + z
    if not (z.isdigit() and len(z) == 5):
        log(file, sid, col, "zip_invalid", raw)
        return None
    return z


def clean_status(raw, file, sid, col):
    v = STATUS_MAP.get(raw.strip().lower())
    if v is None:
        log(file, sid, col, "status_unknown", raw)
    elif raw != v:
        log(file, sid, col, "status_code", raw, f"translated to {v}")
    return v


def clean_opt_in(raw, file, sid, col):
    v = raw.strip().lower()
    if v == "":
        log(file, sid, col, "opt_in_blank", raw, "left unknown; needs consent confirmation")
        return None
    if v in OPT_IN_YES or v in OPT_IN_NO:
        log(file, sid, col, "opt_in_code", raw, "converted to true/false")
        return v in OPT_IN_YES
    log(file, sid, col, "opt_in_blank", raw, "unrecognized value; left unknown")
    return None


def clean_revenue(raw, file, sid, col):
    if raw.strip() == "":
        return None, True
    log(file, sid, col, "revenue_text", raw, "converted to number")
    value = float(raw.replace("$", "").replace(",", ""))
    if value < 0:
        log(file, sid, col, "revenue_negative", raw, "event held back for review")
        return value, False
    return value, True


# Personal data patterns for free-text scanning (checks EVERY row, not a sample)
DOB_RX = re.compile(r"\b(DOB|date of birth|born)\b[^.]{0,20}\d{1,2}/\d{1,2}/\d{4}", re.IGNORECASE)
PHONE_RX = re.compile(r"(\+?1[\s\-]?)?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4}")


def target_of(file, column):
    row = mapping[(mapping.source_file == file) & (mapping.source_column == column)]
    return row.target_field.iloc[0]


def columns_for(file):
    """{target_field: source_column} for this file, from the approved mapping."""
    m = mapping[(mapping.source_file == file) & (mapping.target_field != "ignore")]
    return dict(zip(m.target_field, m.source_column))


# ---------------------------------------------------------------------------
# CRM -> profiles_staged
# ---------------------------------------------------------------------------
F = "crm_contacts.csv"
crm = pd.read_csv(MESSY / F, dtype=str, keep_default_na=False)
c = columns_for(F)
profiles = []
for _, r in crm.iterrows():
    sid = r[c["source_ids"]]
    profiles.append({
        "source_ids": sid,
        "email": clean_email(r[c["email"]], F, sid, c["email"]),
        "phone": clean_phone(r[c["phone"]], F, sid, c["phone"]),
        "first_name": r[c["first_name"]].strip().title(),
        "last_name": r[c["last_name"]].strip().title(),
        "birth_date": clean_datetime(r[c["birth_date"]], "%m/%d/%Y", F, sid, c["birth_date"], date_only=True)[0],
        "city": r[c["city"]].strip().title(),
        "state": clean_state(r[c["state"]], F, sid, c["state"]),
        "postal_code": clean_zip(r[c["postal_code"]], F, sid, c["postal_code"]),
        "lifecycle_status": clean_status(r[c["lifecycle_status"]], F, sid, c["lifecycle_status"]),
        "marketing_opt_in": clean_opt_in(r[c["marketing_opt_in"]], F, sid, c["marketing_opt_in"]),
        "created_at": clean_datetime(r[c["created_at"]], "%m/%d/%Y %H:%M", F, sid, c["created_at"])[0],
        **custom_values(r, c, "profiles"),
    })
profiles = pd.DataFrame(profiles)
known_emails = set(profiles["email"].dropna())

# ---------------------------------------------------------------------------
# Web + support -> events_staged
# ---------------------------------------------------------------------------
events, held_back = [], []

F = "web_events.csv"
web = pd.read_csv(MESSY / F, dtype=str, keep_default_na=False)
c = columns_for(F)
for _, r in web.iterrows():
    sid = r[c["event_id"]]
    email = clean_email(r[c["email"]], F, sid, c["email"])
    etype = EVENT_MAP.get(r[c["event_type"]])
    if etype and etype != r[c["event_type"]]:
        log(F, sid, c["event_type"], "event_type_code", r[c["event_type"]], f"translated to {etype}")
    ts, dt = clean_datetime(r[c["event_timestamp"]], "epoch", F, sid, c["event_timestamp"])
    revenue, ok = clean_revenue(r[c["revenue"]], F, sid, c["revenue"])
    if dt and dt > NOW:
        log(F, sid, c["event_timestamp"], "timestamp_future", r[c["event_timestamp"]], "event held back for review")
        ok = False
    if email and email not in known_emails:
        log(F, sid, c["email"], "event_unmatched", r[c["email"]], "kept; may match in Phase 4 or be an unknown visitor")
    row = {"event_id": sid, "email": email, "event_type": etype, "event_timestamp": ts,
           "revenue": revenue, "channel": "email" if etype == "email_open" else "web", "source_system": "web",
           **custom_values(r, c, "events")}
    (events if ok else held_back).append(row)

F = "support_tickets.csv"
sup = pd.read_csv(MESSY / F, dtype=str, keep_default_na=False)
c = columns_for(F)
for _, r in sup.iterrows():
    sid = r[c["event_id"]]
    email = clean_email(r[c["email"]], F, sid, c["email"])
    phone = clean_phone(r[c["phone"]], F, sid, c["phone"])
    first, _, last = r[c["split:first_name,last_name"]].strip().partition(" ")
    ts, dt = clean_datetime(r[c["event_timestamp"]], "%b %d, %Y %I:%M %p", F, sid, c["event_timestamp"])
    notes = r["notes"]  # ignored for loading, but scanned for personal data
    if DOB_RX.search(notes) or PHONE_RX.search(notes):
        log(F, sid, "notes", "sensitive_in_notes", "[redacted]", "exclude notes from load; tell customer")
    if email and email not in known_emails:
        log(F, sid, c["email"], "event_unmatched", r[c["email"]], "kept; may match in Phase 4")
    events.append({"event_id": sid, "email": email, "event_type": "support_ticket", "event_timestamp": ts,
                   "revenue": None, "channel": "support", "source_system": "support",
                   "phone": phone, "first_name": first.title(), "last_name": last.title(),
                   **custom_values(r, c, "events")})

# ---------------------------------------------------------------------------
# Write outputs
# ---------------------------------------------------------------------------
profiles.to_csv(OUT / "profiles_staged.csv", index=False)
pd.DataFrame(events).to_csv(OUT / "events_staged.csv", index=False)
pd.DataFrame(held_back).to_csv(OUT / "events_held_back.csv", index=False)
iss = pd.DataFrame(issues)
iss.to_csv(OUT / "issues.csv", index=False)

SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def generic_action(a):
    """Strip row-specific values so the summary describes the fix for the whole group."""
    a = re.sub(r"converted to [A-Z]{2}$", "converted to 2-letter code", a)
    a = re.sub(r"padded to 0\d{4}$", "padded to 5 digits", a)
    a = re.sub(r"translated to \w+$", "translated to standard value", a)
    return re.sub(r"likely typo for \S+;", "likely domain typo;", a)


iss["action"] = iss["action"].map(generic_action)
summary = (iss.groupby(["check", "severity", "description"])
           .agg(rows=("source_id", "nunique"),
                files=("source_file", lambda s: ", ".join(sorted(set(s)))),
                examples=("raw_value", lambda s: " | ".join(pd.Series(s.unique()).head(3).astype(str))),
                action=("action", lambda s: s.mode().iloc[0] if s.str.len().gt(0).any() else ""))
           .reset_index())
summary["order"] = summary["severity"].map(SEV_ORDER)
summary = summary.sort_values(["order", "rows"], ascending=[True, False]).drop(columns="order")
summary.to_csv(OUT / "issue_summary.csv", index=False)

print(f"Staged {len(profiles)} profile records and {len(events):,} events ({len(held_back)} held back)")
print(f"Logged {len(iss):,} issues across {summary['check'].nunique()} checks\n")
print(summary[["severity", "check", "rows", "files"]].to_string(index=False))
