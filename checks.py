"""
Quality checks and standardizing (Python only, no AI).

Works for any client's files: what a value means comes from the approved mapping, not from
the file's name. If a column maps to `phone`, the phone rules apply; if it maps to a date
field, its date format is detected from the values themselves.

Rules are deterministic on purpose: "is this a valid date?" has one right answer, so it
doesn't need a language model. Claude writes the report on top of this (report.py).

Outputs (in the client's out/staged/):
  profiles_staged.csv   one row per person record, cleaned (duplicates NOT merged yet)
  events_staged.csv     cleaned events that passed validity checks
  events_held_back.csv  events that failed (future dates, negative amounts)
  issues.csv            one row per problem found
  issue_summary.csv     problems grouped by check, with counts and examples
"""

import hashlib
import re
from datetime import datetime, timezone

import pandas as pd

import paths
from schema import CUSTOM_FIELDS, allowed_values, load_core_settings, unused_fields

OUT = paths.out("staged")
NOW = datetime(2026, 12, 3, 23, 59, tzinfo=timezone.utc)  # "today" for the future-date check

mapping = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv", keep_default_na=False)
CUSTOM = {f["name"]: f for f in CUSTOM_FIELDS}  # shared core fields + this client's custom fields
ALLOWED = allowed_values()              # allowed values per fixed-list core field (client edits applied)
CUSTOMIZED = set(load_core_settings()["allowed"])  # fields whose list this client changed
UNUSED = unused_fields()                # core fields this client marked "not used"
VALUE_MAP = {f: {k.lower(): v for k, v in m.items()}  # template / client translations, e.g. "e" -> "enrolled"
             for f, m in load_core_settings()["value_map"].items()}

# ---------------------------------------------------------------------------
# Value translation tables (a person confirms the codes via the review queue)
# ---------------------------------------------------------------------------
STATUS_MAP = {
    **{k: "active" for k in ["active", "a", "e", "1", "current", "enrolled", "customer", "member", "open"]},
    **{k: "lead" for k in ["lead", "prospect", "applicant", "pre-reg", "pre-registered", "pending", "new"]},
    **{k: "churned" for k in ["former", "churned", "inactive", "withdrawn", "w", "cancelled", "canceled",
                              "closed", "discharged", "lapsed", "transferred"]},
}
OPT_IN_YES = {"y", "yes", "1", "true", "granted", "opted in", "opted-in", "opt-in", "subscribed", "consented"}
OPT_IN_NO = {"n", "no", "0", "false", "denied", "opted out", "opted-out", "opt-out", "unsubscribed", "declined"}
EVENT_SYNONYMS = {
    "pageview": "page_view", "page view": "page_view", "page_view": "page_view",
    "order_completed": "purchase", "purchase": "purchase", "order": "purchase", "checkout_complete": "purchase",
    "email_opened": "email_open", "email open": "email_open", "email_open": "email_open",
    "ticket": "support_ticket", "support_ticket": "support_ticket",
}
STATES = {"new york": "NY", "new jersey": "NJ", "massachusetts": "MA", "connecticut": "CT",
          "california": "CA", "texas": "TX", "illinois": "IL", "florida": "FL", "washington": "WA",
          "georgia": "GA", "pennsylvania": "PA", "ohio": "OH", "michigan": "MI", "arizona": "AZ",
          "colorado": "CO", "oregon": "OR", "virginia": "VA", "north carolina": "NC", "minnesota": "MN"}
VALID_STATES = set(STATES.values()) | {
    "AL", "AK", "AR", "DE", "DC", "HI", "ID", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MS", "MO", "MT",
    "NE", "NV", "NH", "NM", "ND", "OK", "RI", "SC", "SD", "TN", "UT", "VT", "WV", "WI", "WY"}
COMMON_DOMAIN_TYPOS = {"gmial.com": "gmail.com", "gamil.com": "gmail.com", "yaho.com": "yahoo.com",
                       "outlok.com": "outlook.com", "hotmial.com": "hotmail.com"}
DATE_FORMATS = ["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%m/%d/%Y", "%m/%d/%y",
                "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y %I:%M %p", "%b %d, %Y", "%d %b %Y"]

CHECKS = {
    "email_missing": ("high", "Email is blank, so the record can't be matched by email"),
    "email_invalid": ("medium", "Email is not a valid address"),
    "email_case": ("low", "Email had uppercase letters or spaces (cleaned)"),
    "phone_format": ("medium", "Phone number not in E.164 format (converted)"),
    "phone_invalid": ("medium", "Phone number doesn't have 10 digits"),
    "date_format": ("high", "Date/time not in ISO 8601 (converted)"),
    "date_invalid": ("high", "Date/time could not be read"),
    "century_fixed": ("medium", "Two-digit birth year read as the future (moved back 100 years)"),
    "state_format": ("low", "State not a 2-letter uppercase code (converted)"),
    "state_invalid": ("medium", "State not recognized"),
    "zip_leading_zero": ("low", "ZIP code lost its leading zero (padded to 5 digits)"),
    "zip_invalid": ("medium", "ZIP code not 5 digits"),
    "status_code": ("medium", "Status code translated to lifecycle value"),
    "status_unknown": ("medium", "Status code not recognized"),
    "opt_in_code": ("medium", "Consent encoded as text/number (converted to true/false)"),
    "opt_in_blank": ("high", "Consent is blank or unclear: unknown, NOT assumed"),
    "revenue_text": ("high", "Amount stored as text with symbols or commas (converted to number)"),
    "revenue_negative": ("medium", "Negative purchase amount with no refund flag (event held back)"),
    "timestamp_future": ("medium", "Event timestamp is in the future (event held back)"),
    "event_type_code": ("low", "Event name translated to standard event type"),
    "event_type_unlisted": ("low", "Event type not in this client's list of event types (kept as is)"),
    "channel_unknown": ("medium", "Channel not in the allowed list (left blank)"),
    "name_format": ("low", "Name written 'Last, First' (split and reordered)"),
    "hash_invalid": ("medium", "Hashed email is not a valid SHA-256 value"),
    "sensitive_in_notes": ("high", "Free text contains personal data (date of birth, phone or health details)"),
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


def clean_email(raw, file, sid, col, required=True):
    if raw.strip() == "":
        if required:
            log(file, sid, col, "email_missing", raw)
        return None
    email = raw.strip().lower()
    if email != raw:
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
    if raw.strip() == "":
        return None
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


def detect_date_format(values):
    """Pick the format (or 'epoch') that reads the most values in a column."""
    sample = [v.strip() for v in values if str(v).strip()][:300]
    if not sample:
        return None
    if all(re.fullmatch(r"1\d{9}", v) for v in sample):
        return "epoch"
    best, best_ok = None, 0
    for fmt in DATE_FORMATS:
        ok = 0
        for v in sample:
            try:
                datetime.strptime(v, fmt)
                ok += 1
            except ValueError:
                pass
        if ok > best_ok:
            best, best_ok = fmt, ok
    return best if best_ok >= 0.8 * len(sample) else None


def clean_datetime(raw, fmt, file, sid, col, date_only=False, birth=False):
    v = raw.strip()
    if v == "":
        return None, None
    try:
        if fmt == "epoch":
            dt = datetime.fromtimestamp(int(v), tz=timezone.utc)
        else:
            dt = datetime.strptime(v, fmt)
            dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        log(file, sid, col, "date_invalid", raw)
        return None, None
    if birth and dt > NOW:  # 01/02/45 read as 2045: a birth date can't be in the future
        dt = dt.replace(year=dt.year - 100)
        log(file, sid, col, "century_fixed", raw, f"read as {dt.year}")
    out = dt.strftime("%Y-%m-%d") if date_only else dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if v != out:
        log(file, sid, col, "date_format", raw, "converted to ISO 8601 (assumed UTC if no zone)")
    return out, dt


def clean_state(raw, file, sid, col):
    s = raw.strip()
    if s == "":
        return None
    code = s.upper() if s.upper() in VALID_STATES else STATES.get(s.lower())
    if code is None:
        log(file, sid, col, "state_invalid", raw)
        return None
    if code != s:
        log(file, sid, col, "state_format", raw, f"converted to {code}")
    return code


def clean_zip(raw, file, sid, col):
    z = raw.strip()
    if z == "":
        return None
    z = z.split("-")[0]  # ZIP+4 -> ZIP
    if z.isdigit() and len(z) == 4:
        log(file, sid, col, "zip_leading_zero", raw, "padded to 0" + z)
        return "0" + z
    if not (z.isdigit() and len(z) == 5):
        log(file, sid, col, "zip_invalid", raw)
        return None
    return z


def clean_status(raw, file, sid, col):
    if raw.strip() == "":
        return None
    allowed = ALLOWED["lifecycle_status"]
    key = raw.strip().lower()
    v = key if key in allowed else (VALUE_MAP.get("lifecycle_status", {}).get(key) or STATUS_MAP.get(key))
    if v not in allowed:
        log(file, sid, col, "status_unknown", raw)
        return None
    if raw != v:
        log(file, sid, col, "status_code", raw, f"translated to {v}")
    return v


def clean_channel(raw, file, sid, col):
    v = raw.strip().lower()
    if not v:
        return None
    v = VALUE_MAP.get("channel", {}).get(v, v)
    if v not in ALLOWED["channel"]:
        log(file, sid, col, "channel_unknown", raw, "left blank; not one of " + ", ".join(ALLOWED["channel"]))
        return None
    return v


def clean_opt_in(raw, file, sid, col):
    v = raw.strip().lower()
    if v in OPT_IN_YES or v in OPT_IN_NO:
        log(file, sid, col, "opt_in_code", raw, "converted to true/false")
        return v in OPT_IN_YES
    log(file, sid, col, "opt_in_blank", raw, "left unknown; needs consent confirmation")
    return None


def clean_revenue(raw, file, sid, col):
    v = raw.strip()
    if v == "":
        return None, True
    number = re.sub(r"[^\d.\-]", "", v)
    try:
        value = float(number)
    except ValueError:
        return None, True
    if v != number:
        log(file, sid, col, "revenue_text", raw, "converted to number")
    if value < 0:
        log(file, sid, col, "revenue_negative", raw, "event held back for review")
        return value, False
    return value, True


def clean_event_type(raw, file, sid, col):
    v = raw.strip()
    if v == "":
        return None
    std = (VALUE_MAP.get("event_type", {}).get(v.lower()) or EVENT_SYNONYMS.get(v.lower())
           or re.sub(r"[^a-z0-9]+", "_", v.lower()).strip("_"))
    allowed = ALLOWED["event_type"]
    if std not in allowed:  # "addtocart" -> "add_to_cart" when that's an allowed value
        squashed = {a.replace("_", ""): a for a in allowed}
        std = squashed.get(std.replace("_", ""), std)
    if std != v:
        log(file, sid, col, "event_type_code", raw, f"translated to {std}")
    if std not in allowed and "event_type" in CUSTOMIZED:
        log(file, sid, col, "event_type_unlisted", raw, "kept as is; add it to the list if it's valid")
    return std


def split_name(raw, file, sid, col):
    v = raw.strip()
    if "," in v:  # "Last, First"
        last, _, first = v.partition(",")
        log(file, sid, col, "name_format", raw, "reordered to First Last")
        return first.strip().title(), last.strip().title()
    first, _, last = v.partition(" ")
    return first.strip().title(), last.strip().title()


def clean_hash(raw, file, sid, col):
    v = raw.strip().lower()
    if v == "":
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", v):
        log(file, sid, col, "hash_invalid", raw)
        return None
    return v


def clean_custom(raw, ftype):
    v = str(raw).strip()
    if v == "":
        return None
    if ftype == "number":
        try:
            return float(re.sub(r"[^\d.\-]", "", v))
        except ValueError:
            return None
    if ftype == "true/false":
        low = v.lower()
        return True if low in OPT_IN_YES else False if low in OPT_IN_NO else None
    if ftype == "date":  # standardize to YYYY-MM-DD when the value is a recognizable date
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(v, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return v


# Personal data patterns for free text (checks EVERY row, not a sample)
DOB_RX = re.compile(r"\b(DOB|date of birth|born)\b[^.]{0,20}\d{1,2}/\d{1,2}/\d{2,4}", re.IGNORECASE)
PHONE_RX = re.compile(r"(\+?1[\s\-]?)?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4}")
HEALTH_RX = re.compile(r"\b(diagnos\w*|prescri\w*|\d+\s?mg\b|medication|symptom\w*|allerg\w*|ICD-?10)\b", re.IGNORECASE)


def looks_like_free_text(series):
    vals = series[series.str.strip() != ""]
    return len(vals) > 0 and vals.str.len().mean() > 25 and vals.str.contains(" ").mean() > 0.8


# ---------------------------------------------------------------------------
# Run every file through the rules its mapping implies
# ---------------------------------------------------------------------------
profiles, events, held_back = [], [], []
for src in paths.sources():
    F, role = src["file"], src["role"]
    df = pd.read_csv(paths.files_dir() / F, dtype=str, keep_default_na=False)
    m = mapping[(mapping.source_file == F)]
    target_of = dict(zip(m.source_column, m.target_field))
    col_of = {t: c for c, t in target_of.items() if t != "ignore"}
    date_fmt = {c: detect_date_format(df[c]) for c, t in target_of.items()
                if t in ("birth_date", "created_at", "event_timestamp")}
    id_col = col_of.get("source_ids" if role == "people" else "event_id")
    free_text = [c for c, t in target_of.items() if t == "ignore" and looks_like_free_text(df[c])]

    for i, r in df.iterrows():
        sid = r[id_col].strip() if id_col and r[id_col].strip() else f"{F}#{i + 1}"
        rec = {"source_file": F}
        ok = True
        for col, target in target_of.items():
            raw = r[col]
            if target == "ignore" or target in UNUSED:
                continue
            if target == "email":
                rec["email"] = clean_email(raw, F, sid, col, required=(role == "people"))
            elif target == "alternate_emails":
                rec["alternate_emails"] = clean_email(raw, F, sid, col, required=False)
            elif target == "phone":
                rec["phone"] = clean_phone(raw, F, sid, col)
            elif target in ("first_name", "last_name", "city"):
                rec[target] = raw.strip().title() or None
            elif target == "split:first_name,last_name":
                rec["first_name"], rec["last_name"] = split_name(raw, F, sid, col)
            elif target in ("birth_date", "created_at", "event_timestamp"):
                fmt = date_fmt.get(col)
                if fmt is None and raw.strip():
                    log(F, sid, col, "date_invalid", raw)
                    rec[target] = None
                    continue
                val, dt = clean_datetime(raw, fmt, F, sid, col, date_only=(target == "birth_date"),
                                         birth=(target == "birth_date"))
                rec[target] = val
                if target == "event_timestamp" and dt and dt > NOW:
                    log(F, sid, col, "timestamp_future", raw, "event held back for review")
                    ok = False
            elif target == "state":
                rec["state"] = clean_state(raw, F, sid, col)
            elif target == "postal_code":
                rec["postal_code"] = clean_zip(raw, F, sid, col)
            elif target == "lifecycle_status":
                rec["lifecycle_status"] = clean_status(raw, F, sid, col)
            elif target == "marketing_opt_in":
                rec["marketing_opt_in"] = clean_opt_in(raw, F, sid, col)
            elif target == "revenue":
                rec["revenue"], valid = clean_revenue(raw, F, sid, col)
                ok = ok and valid
            elif target == "event_type":
                rec["event_type"] = clean_event_type(raw, F, sid, col)
            elif target == "email_sha256":
                rec["email_sha256"] = clean_hash(raw, F, sid, col)
            elif target in ("person_ref", "source_ids", "event_id", "profile_id"):
                rec["person_ref" if target == "person_ref" else ("source_ids" if role == "people" else "event_id")] = raw.strip() or None
            elif target == "channel":
                rec["channel"] = clean_channel(raw, F, sid, col)
            elif target in CUSTOM and CUSTOM[target]["type"] == "phone":
                rec[target] = clean_phone(raw, F, sid, col)  # same rules as the core phone field (E.164)
            elif target in CUSTOM:
                rec[target] = clean_custom(raw, CUSTOM[target]["type"])
        for col in free_text:
            if DOB_RX.search(r[col]) or PHONE_RX.search(r[col]) or HEALTH_RX.search(r[col]):
                log(F, sid, col, "sensitive_in_notes", "[redacted]", "exclude from load; tell customer")

        if role == "people":
            rec["source_ids"] = sid
            if "email" not in rec:
                rec["email"] = None
            profiles.append(rec)
        else:
            rec["event_id"] = sid
            rec["source_system"] = F.rsplit(".", 1)[0]
            (events if ok else held_back).append(rec)

# ---------------------------------------------------------------------------
# Write outputs
# ---------------------------------------------------------------------------
PROFILE_COLS = ["source_ids", "source_file", "email", "alternate_emails", "phone", "first_name", "last_name",
                "birth_date", "city", "state", "postal_code", "lifecycle_status", "marketing_opt_in", "created_at"]
EVENT_COLS = ["event_id", "source_file", "source_system", "email", "email_sha256", "person_ref", "phone",
              "first_name", "last_name", "event_type", "event_timestamp", "revenue", "channel"]
custom_profile = [f for f, d in CUSTOM.items() if d["table"] == "profiles"]
custom_event = [f for f, d in CUSTOM.items() if d["table"] == "events"]

# (fields marked "not used" stay as empty columns here; match.py leaves them out of the final output)
p = pd.DataFrame(profiles).reindex(columns=PROFILE_COLS + custom_profile)
p.to_csv(OUT / "profiles_staged.csv", index=False)
pd.DataFrame(events).reindex(columns=EVENT_COLS + custom_event).to_csv(OUT / "events_staged.csv", index=False)
pd.DataFrame(held_back).reindex(columns=EVENT_COLS + custom_event).to_csv(OUT / "events_held_back.csv", index=False)

iss = pd.DataFrame(issues, columns=["source_file", "source_id", "column", "check", "severity",
                                    "description", "raw_value", "action"])
iss.to_csv(OUT / "issues.csv", index=False)


def generic_action(a):
    """Strip row-specific values so the summary describes the fix for the whole group."""
    a = re.sub(r"converted to [A-Z]{2}$", "converted to 2-letter code", a)
    a = re.sub(r"padded to 0\d{4}$", "padded to 5 digits", a)
    a = re.sub(r"translated to \S+$", "translated to standard value", a)
    a = re.sub(r"read as \d{4}$", "moved back 100 years", a)
    return re.sub(r"likely typo for \S+;", "likely domain typo;", a)


iss["action"] = iss["action"].map(generic_action)
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}
if len(iss):
    summary = (iss.groupby(["check", "severity", "description"])
               .agg(rows=("source_id", "nunique"),
                    files=("source_file", lambda s: ", ".join(sorted(set(s)))),
                    examples=("raw_value", lambda s: " | ".join(pd.Series(s.unique()).head(3).astype(str))),
                    action=("action", lambda s: s.mode().iloc[0] if s.str.len().gt(0).any() else ""))
               .reset_index())
    summary["order"] = summary["severity"].map(SEV_ORDER)
    summary = summary.sort_values(["order", "rows"], ascending=[True, False]).drop(columns="order")
else:
    summary = pd.DataFrame(columns=["check", "severity", "description", "rows", "files", "examples", "action"])
summary.to_csv(OUT / "issue_summary.csv", index=False)

print(f"Staged {len(profiles)} person records and {len(events):,} events ({len(held_back)} held back)")
print(f"Logged {len(iss):,} issues across {summary['check'].nunique()} checks\n")
print(summary[["severity", "check", "rows", "files"]].to_string(index=False))
