"""
Phase 2 - Field mapping.

For each messy file:
  1. PROFILE (Python, deterministic): look at every column's name, fill rate,
     distinct values, sample values and simple patterns (looks like an email? a date?).
  2. MAP (Claude, judgment): send the target schema + the column profiles to Claude
     and get back, for each column, a target field, a confidence level and a reason.
  3. ROUTE: high-confidence mappings are accepted; medium/low go to a human review queue.

Usage:
    export ANTHROPIC_API_KEY=sk-...        # your key from console.anthropic.com
    python mapper.py                       # calls Claude for each file
    python mapper.py --offline             # re-uses saved responses in mappings/ (no API call)
"""

import argparse
import json
import os
import re
from pathlib import Path

import pandas as pd

import review_store
from schema import (ALLOWED_TARGETS, CUSTOM_FIELDS, EVENTS, PROFILES, SPECIAL_TARGETS, clean_field_name,
                    unused_fields)

try:  # read the API key from a .env file if present
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

ROOT = Path(__file__).parent
import paths

OUT = paths.out("mappings")   # this client's results folder
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 16000  # room for Claude to think AND write the answer

def reply_text(msg):
    """Return Claude's written answer, skipping any 'thinking' blocks."""
    texts = [b.text for b in msg.content if b.type == "text"]
    if not texts:
        raise RuntimeError(f"Claude returned no written answer (stop_reason={msg.stop_reason}). "
                           "If stop_reason is max_tokens, raise MAX_TOKENS at the top of this file.")
    return "".join(texts)


# ---------------------------------------------------------------------------
# Step 1 - Profile each column (no AI here; just facts about the data)
# ---------------------------------------------------------------------------
PATTERNS = {
    "email_like": r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$",
    "phone_like": r"^[\d\s\-\+\(\)]{10,16}$",
    "slash_date": r"^\d{1,2}/\d{1,2}/\d{4}$",
    "slash_date_2digit": r"^\d{1,2}/\d{1,2}/\d{2}$",
    "iso_date": r"^\d{4}-\d{2}-\d{2}$",
    "iso_datetime": r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}",
    "day_mon_year": r"^\d{1,2}-[A-Za-z]{3}-\d{4}$",
    "sha256_hex": r"^[0-9a-f]{64}$",
    "slash_datetime": r"^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}",
    "text_date": r"^[A-Z][a-z]{2} \d{1,2}, \d{4}",
    "unix_epoch": r"^1\d{9}$",
    "money_text": r"^-?\$[\d,]+\.\d{2}$",
    "digits_only": r"^\d+$",
}


def profile_column(series: pd.Series, seed: int = 7) -> dict:
    values = series.dropna().astype(str).str.strip()
    values = values[values != ""]
    distinct = values.unique()
    samples = pd.Series(distinct).sample(min(8, len(distinct)), random_state=seed).tolist() if len(distinct) else []
    patterns = {}
    for name, rx in PATTERNS.items():
        share = values.str.match(rx, case=False).mean() if len(values) else 0
        if share >= 0.05:
            patterns[name] = f"{share:.0%}"
    return {
        "column": series.name,
        "filled": f"{len(values) / len(series):.0%}",
        "distinct_values": int(len(distinct)),
        "samples": samples,
        "patterns": patterns,
    }


def profile_file(path: Path) -> dict:
    # dtype=str keeps values exactly as the customer sent them (e.g. ZIP "08775" stays "08775")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return {"file": path.name, "rows": len(df), "columns": [profile_column(df[c]) for c in df.columns]}


# ---------------------------------------------------------------------------
# Step 2 - Ask Claude to map columns to the target schema
# ---------------------------------------------------------------------------
SYSTEM = """You are a data onboarding specialist at a customer data platform.
A new customer has sent an export from one of their systems. Map each source column
to the platform's target schema. Be careful and honest about uncertainty: a wrong
mapping silently corrupts data, so when a choice is not clear, lower your confidence
so a human reviews it."""


def build_prompt(profile: dict, role: str = "people") -> str:
    schema_lines = ["PROFILES table (one row per person):"]
    schema_lines += [f"  - {k}: {v}" for k, v in PROFILES.items()]
    schema_lines += ["EVENTS table (one row per action; an event links to a person by email, "
                     "by a hashed email, or by an ID that points to a person record):"]
    schema_lines += [f"  - {k}: {v}" for k, v in EVENTS.items()]
    schema_lines += ["Special answers:"]
    schema_lines += [f"  - {k}: {v}" for k, v in SPECIAL_TARGETS.items()]

    return f"""TARGET SCHEMA
{chr(10).join(schema_lines)}

ALLOWED target_field VALUES
{json.dumps(ALLOWED_TARGETS)}

SOURCE FILE PROFILE ({profile['file']}, {profile['rows']} rows)
This file holds {"PEOPLE records (one row per person): map to PROFILES fields" if role == "people" else "EVENTS (one row per action): map to EVENTS fields, plus the person fields (email, phone, name) or person_ref / email_sha256 that link each event to a person"}.
{json.dumps(profile['columns'], indent=2)}

INSTRUCTIONS
For every source column, return one object with:
  - source_column: exact column name
  - target_field: one value from ALLOWED target_field VALUES
  - confidence: "high" (name and values both clearly agree), "medium" (values fit but the
    name is unclear, or two columns compete for the same field), or "low" (a guess)
  - reason: one short sentence a non-technical reviewer can follow: what the values look like
    and why that points to this field. Quote 1-2 example values. No jargon (avoid words like
    "pattern", "distinct", "E.164", "ISO", "schema"). Example: "Every value is a 5-digit number
    like 03112 or 70332, which is what US ZIP codes look like."
  - value_issues: short list of problems in the values that must be fixed before loading
    (formats to standardize, ambiguous codes, blanks, sensitive data). Empty list if none.
  - suggested_custom_field: when target_field is "ignore" but the column could still be useful
    to the business (a category, a device type, a loyalty tier, a region), suggest adding it as
    a custom field for this client: {{"name": "snake_case_name", "table": "profiles" or "events",
    "type": "text" | "number" | "phone" | "true/false" | "date"}}. Use null for columns with no business
    value (internal timestamps, free-text notes) or that already map to a field.
Fields marked "custom" were added for this client; map to them when they fit.
Rules: use each target_field at most once per file (except "ignore"); never map a source ID
to profile_id; if two columns compete for one field, pick the better one and mention the
other in both reasons.
Return ONLY a JSON array, no other text."""


def call_claude(prompt: str) -> str:
    import anthropic  # imported here so --offline works without the package

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    msg = client.messages.create(
        model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    return reply_text(msg)


def parse_mapping(text: str) -> list:
    match = re.search(r"\[.*\]", text, re.DOTALL)  # tolerate stray text around the JSON
    mapping = json.loads(match.group(0))
    unused = unused_fields()
    for m in mapping:  # guard against answers outside the allowed list
        if m["target_field"] in unused:  # the client switched this core field off: leave it out
            m["reason"] += f" [{m['target_field']} is marked 'not used' for this client, so it's left out]"
            m["target_field"], m["confidence"] = "ignore", "high"
        elif m["target_field"] not in ALLOWED_TARGETS:
            m["reason"] += f" [Invalid target '{m['target_field']}' replaced with ignore]"
            m["target_field"], m["confidence"] = "ignore", "low"
    return mapping


# ---------------------------------------------------------------------------
# Guardrail - don't rely only on the model's own confidence
# ---------------------------------------------------------------------------
# Most specific value type first: a Unix timestamp is also all digits, but "unix_epoch" says more.
TYPE_PRIORITY = ["sha256_hex", "unix_epoch", "iso_datetime", "slash_datetime", "iso_date", "slash_date",
                 "slash_date_2digit", "day_mon_year", "text_date", "email_like", "money_text",
                 "phone_like", "digits_only"]


def value_type(col_profile):
    """A column's dominant value type: the most specific pattern matching 80%+ of its values."""
    shares = {k: int(v.rstrip("%")) for k, v in col_profile["patterns"].items()}
    return next((t for t in TYPE_PRIORITY if shares.get(t, 0) >= 80), None)


def match_template_fields(mapping, role):
    """A left-out column whose name matches an industry or custom field (e.g. 'store' -> store_id) is
    offered for that field, at medium confidence so a person confirms it. Covers answers saved before
    the field existed."""
    table = "profiles" if role == "people" else "events"
    names = {}
    for f in CUSTOM_FIELDS:
        if f["table"] == table:
            for alias in [f["name"]] + f.get("aliases", []):
                names[clean_field_name(alias)] = f["name"]
    taken = {m["target_field"] for m in mapping}
    for m in mapping:
        hit = names.get(clean_field_name(m["source_column"]))
        if m["target_field"] == "ignore" and hit and hit not in taken:
            m["reason"] += f" [Its name matches the '{hit}' field in this client's schema, so it's offered for that field.]"
            m["target_field"], m["confidence"], m["status"] = hit, "medium", "needs_review"
            taken.add(hit)


def apply_guardrail(profile, mapping):
    """If two or more columns hold the same kind of value and at least one is mapped to a real
    field, they compete for it (e.g. Created vs Last_Modified). Send all of them to review,
    whatever confidence the model gave. Returns the number of columns it overrode."""
    types = {c["column"]: value_type(c) for c in profile["columns"]}
    groups = {}
    for m in mapping:
        t = types.get(m["source_column"])
        if t:
            groups.setdefault(t, []).append(m)
    overridden = 0
    for t, group in groups.items():
        if len(group) < 2 or all(m["target_field"] == "ignore" for m in group):
            continue
        names = [m["source_column"] for m in group]
        for m in group:
            others = ", ".join(n for n in names if n != m["source_column"])
            if m["status"] == "accepted":
                overridden += 1
            m["status"] = "needs_review"
            m["guardrail"] = f"competes with {others} (same value type: {t})"
    return overridden


# Fields where a wrong mapping is costly even if the model is sure: these always get a person's sign-off
MUST_REVIEW = {
    "person_ref": "links each event to a person; a wrong pick puts one person's activity on someone else",
    "email_sha256": "links each event to a person by hashed email; a wrong pick mislinks activity",
    "alternate_emails": "adds emails used for matching; a shared address (like a guardian's) would mislink people",
    "marketing_opt_in": "decides who can be messaged; a wrong pick misstates consent",
}


def apply_must_review(mapping):
    """Send every column mapped to a must-review field to a person. Returns how many it overrode."""
    overridden = 0
    for m in mapping:
        why = MUST_REVIEW.get(m["target_field"])
        if why:
            if m["status"] == "accepted":
                overridden += 1
            m["status"] = "needs_review"
            m["guardrail"] = (m["guardrail"] + "; " if m["guardrail"] else "") + f"must-review field: {why}"
    return overridden


# Same personal-data patterns checks.py uses to keep free text out of the load
DOB_RX = re.compile(r"\b(DOB|date of birth|born)\b[^.]{0,20}\d{1,2}/\d{1,2}/\d{2,4}", re.IGNORECASE)
PHONE_RX = re.compile(r"(\+?1[\s\-]?)?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4}")
HEALTH_RX = re.compile(r"\b(diagnos\w*|prescri\w*|\d+\s?mg\b|medication|symptom\w*|allerg\w*|ICD-?10)\b", re.IGNORECASE)


def has_personal_data(series):
    """Free text (long values with spaces) where some rows mention a birth date, phone or health detail."""
    vals = series[series.str.strip() != ""]
    if not len(vals) or vals.str.len().mean() <= 25 or vals.str.contains(" ").mean() <= 0.8:
        return False
    return bool(vals.apply(lambda v: bool(DOB_RX.search(v) or PHONE_RX.search(v) or HEALTH_RX.search(v))).any())


def apply_judgment_rules(mapping, df):
    """Two more calls a person should confirm even when the model is sure:
    - splitting one name column into first and last name (the agent is assuming the order);
    - leaving out a free-text column that holds personal data (the client needs to be told).
    Returns how many it overrode."""
    overridden = 0
    for m in mapping:
        why = None
        if str(m["target_field"]).startswith("split:"):
            why = "splits one name column into first and last name, and a person confirms which part is which"
        elif m["target_field"] == "ignore" and m["source_column"] in df.columns and has_personal_data(df[m["source_column"]]):
            why = ("holds personal data in free text (birth dates, phone numbers or health details), so leaving "
                   "it out of the load needs a person's sign-off")
        if why:
            if m["status"] == "accepted":
                overridden += 1
            m["status"] = "needs_review"
            m["guardrail"] = (m["guardrail"] + "; " if m["guardrail"] else "") + f"must-review field: {why}"
    return overridden


# ---------------------------------------------------------------------------
# Step 3 - Route: accept high confidence, send the rest to human review
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="use saved responses instead of calling the API")
    args = ap.parse_args()

    rows = []
    guardrail_overrides = 0
    reviews = review_store.load()
    srcs = paths.sources()
    if not srcs:
        raise SystemExit("This client has no files yet. Add files in the app's Add Data step.")
    for src in srcs:
        name, role = src["file"], src["role"]
        profile = profile_file(paths.files_dir() / name)
        prompt = build_prompt(profile, role)
        (OUT / f"{name}.prompt.txt").write_text(SYSTEM + "\n\n" + prompt)
        saved = OUT / f"{name}.response.json"
        if args.offline:
            if not saved.exists():
                raise SystemExit(f"No saved AI answers for {name} yet. Run once in Live mode (needs an API key).")
            text = saved.read_text()
        else:
            text = call_claude(prompt)
            paths.save_ai_answer("mappings", saved.name, text)
        mapping = parse_mapping(text)
        # show every value for small code lists (e.g. Status), otherwise 4 examples
        samples = {c["column"]: ", ".join(map(str, c["samples"] if c["distinct_values"] <= 8 else c["samples"][:4]))
                   for c in profile["columns"]}
        for m in mapping:
            m["samples"] = samples.get(m["source_column"], "")
            sug = m.get("suggested_custom_field")
            m["suggested_custom"] = json.dumps(sug) if isinstance(sug, dict) and sug.get("name") else ""
            m["source_file"] = name
            m["role"] = role
            m["status"] = "accepted" if m["confidence"] == "high" else "needs_review"
            m["guardrail"] = ""
            m["value_issues"] = "; ".join(m.get("value_issues", []))
        match_template_fields(mapping, role)
        guardrail_overrides += apply_guardrail(profile, mapping)
        guardrail_overrides += apply_must_review(mapping)
        raw = pd.read_csv(paths.files_dir() / name, dtype=str, keep_default_na=False)
        guardrail_overrides += apply_judgment_rules(mapping, raw)
        for m in mapping:  # a person's decision always wins over the model and the guardrail
            m["flagged_for_review"] = m["status"] == "needs_review"
            decision = reviews["mappings"].get(f"{name}::{m['source_column']}")
            if decision:
                m["target_field"] = decision["target"]
                m["status"] = "approved"
        rows.extend(mapping)

    result = pd.DataFrame(rows)[["source_file", "role", "source_column", "target_field", "confidence",
                                 "status", "flagged_for_review", "guardrail", "reason", "samples", "suggested_custom", "value_issues"]]
    result.to_csv(OUT / "proposed_mapping.csv", index=False)

    print(f"Mapped {len(result)} columns across {len(srcs)} files")
    print(result["status"].value_counts().to_string())
    print(f"Guardrail overrode the model's confidence on {guardrail_overrides} column(s)")
    review = result[result["status"] == "needs_review"]
    if len(review):
        print("\nHuman review queue:")
        for _, r in review.iterrows():
            print(f"  [{r.confidence}] {r.source_file} :: {r.source_column} -> {r.target_field}")
            print(f"         {r.reason}")
            if r.guardrail:
                print(f"         GUARDRAIL: {r.guardrail}")


if __name__ == "__main__":
    main()
