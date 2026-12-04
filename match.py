"""
Phase 4 - Duplicate matching and event linking.

Step 1  FIND CANDIDATES (Python): pairs of CRM records that share an email, a phone,
        or a last name + birth date. Comparing every record to every other is slow and
        noisy; "blocking" on shared keys keeps it to plausible pairs.
Step 2  DECIDE (rules first, Claude for the rest):
          - auto-merge only when everything agrees (same name, birth date, and email or phone)
          - auto-separate when nothing but one weak key agrees
          - everything in between goes to Claude, which answers merge / separate / human review
Step 3  BUILD PROFILES: group merged records, assign new profile_ids, pick the best value
        per field ("survivorship"), and never resolve a consent conflict silently.
Step 4  LINK EVENTS: by email first; then recover customers with no CRM email by matching
        support-ticket phone + name, which also gives us their email to link web events.

Usage:
    python match.py             # calls Claude for the uncertain pairs
    python match.py --offline   # re-uses saved decisions in matched/
"""

import argparse
import json
import os
import re
from itertools import combinations
from pathlib import Path

import pandas as pd

import review_store
from schema import CUSTOM_FIELDS

try:  # read the API key from a .env file if present
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

ROOT = Path(__file__).parent
STAGED = ROOT / "staged"
OUT = ROOT / "matched"
OUT.mkdir(exist_ok=True)
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 16000  # room for Claude to think AND write the answer

def reply_text(msg):
    """Return Claude's written answer, skipping any 'thinking' blocks."""
    texts = [b.text for b in msg.content if b.type == "text"]
    if not texts:
        raise RuntimeError(f"Claude returned no written answer (stop_reason={msg.stop_reason}). "
                           "If stop_reason is max_tokens, raise MAX_TOKENS at the top of this file.")
    return "".join(texts)


def load(path):
    """Read as text and turn blanks into real None (not the string 'nan')."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False).astype(object)
    return df.where(df != "", None)


profiles = load(STAGED / "profiles_staged.csv")
events = load(STAGED / "events_staged.csv")
recs = profiles.to_dict("records")
by_id = {r["source_ids"]: r for r in recs}

# ---------------------------------------------------------------------------
# Step 1 - Candidate pairs via blocking keys
# ---------------------------------------------------------------------------
blocks = {}
for r in recs:
    keys = []
    if r["email"]:
        keys.append(("email", r["email"]))
    if r["phone"]:
        keys.append(("phone", r["phone"]))
    if r["last_name"] and r["birth_date"]:
        keys.append(("last+dob", f"{r['last_name']}|{r['birth_date']}"))
    for k in keys:
        blocks.setdefault(k, []).append(r["source_ids"])

pairs = {}
for (key_type, _), ids in blocks.items():
    for a, b in combinations(sorted(ids), 2):
        pairs.setdefault((a, b), set()).add(key_type)


def compare(a, b):
    ra, rb = by_id[a], by_id[b]
    same = lambda f: bool(ra[f]) and ra[f] == rb[f]
    return {
        "email": same("email"), "phone": same("phone"), "first_name": same("first_name"),
        "last_name": same("last_name"), "birth_date": same("birth_date"),
        "postal_code": same("postal_code"),
    }


# ---------------------------------------------------------------------------
# Step 2 - Rules for the clear cases, Claude for the rest
# ---------------------------------------------------------------------------
decisions = []
for i, ((a, b), keys) in enumerate(sorted(pairs.items())):
    m = compare(a, b)
    if m["first_name"] and m["last_name"] and m["birth_date"] and (m["email"] or m["phone"]):
        verdict, how = "merge", "rule: name, birth date and a contact key all match"
    elif sum(m.values()) <= 1:
        verdict, how = "separate", "rule: only one weak field in common"
    else:
        verdict, how = "ask_claude", ""
    decisions.append({"pair_id": f"PAIR-{i + 1:03d}", "record_a": a, "record_b": b,
                      "blocked_on": ", ".join(sorted(keys)), **{f"same_{k}": v for k, v in m.items()},
                      "decision": verdict, "decided_by": how, "claude_reason": ""})

SYSTEM = """You are an identity-resolution specialist at a customer data platform.
Decide whether two customer records describe the SAME person. A false merge (joining two
different people) is worse than a missed merge: it mixes their data and consent. When the
evidence is genuinely split, answer "review" so a human decides."""


def build_prompt(todo):
    fields = ["first_name", "last_name", "email", "phone", "birth_date", "city", "state", "postal_code"]
    blocks_txt = []
    for d in todo:
        ra, rb = by_id[d["record_a"]], by_id[d["record_b"]]
        rows = "\n".join(f"  {f:12s} | {ra[f] or '(blank)':32s} | {rb[f] or '(blank)'}" for f in fields)
        blocks_txt.append(f"{d['pair_id']} (found via shared {d['blocked_on']})\n"
                          f"  {'field':12s} | {d['record_a']:32s} | {d['record_b']}\n{rows}")
    return f"""Compare each pair of CRM records below.

{chr(10).join(blocks_txt)}

For each pair return an object with:
  - pair_id
  - decision: "merge", "separate", or "review"
  - confidence: "high", "medium", or "low"
  - reason: one short sentence a non-technical reviewer can follow, naming what matches and
    what differs. Example: "Same phone, birth date and address; Mike is short for Michael, and
    the two different emails could both be his."
Consider nicknames, shared household emails, and whether personal identifiers
(birth date, phone) agree or conflict. Return ONLY a JSON array."""


def call_claude(prompt):
    import anthropic
    msg = anthropic.Anthropic().messages.create(
        model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, messages=[{"role": "user", "content": prompt}])
    return reply_text(msg)


ap = argparse.ArgumentParser()
ap.add_argument("--offline", action="store_true")
args = ap.parse_args()

todo = [d for d in decisions if d["decision"] == "ask_claude"]
prompt = build_prompt(todo)
(OUT / "pairs.prompt.txt").write_text(SYSTEM + "\n\n" + prompt)
saved = OUT / "pairs.response.json"
if todo:
    text = saved.read_text() if args.offline else call_claude(prompt)
    saved.write_text(text)
    answers = {a["pair_id"]: a for a in json.loads(re.search(r"\[.*\]", text, re.DOTALL).group(0))}
    for d in todo:
        a = answers.get(d["pair_id"], {"decision": "review", "confidence": "low", "reason": "no answer"})
        # Only a confident "merge" merges; anything else stays separate until a person approves
        d["decision"] = a["decision"] if a["decision"] != "merge" or a["confidence"] == "high" else "review"
        d["decided_by"] = f"claude ({a['confidence']}): {a['reason']}"
        d["claude_reason"] = a["reason"]

# A person's decision always wins (set in the app's review queue, saved in reviews.json)
pair_reviews = review_store.load()["pairs"]
for d in decisions:
    person = pair_reviews.get(f"{d['record_a']}|{d['record_b']}")
    if person:
        d["decided_by"] = f"person: {person} (model said {d['decision']}; {d['decided_by']})"
        d["decision"] = person

pd.DataFrame(decisions).to_csv(OUT / "pair_decisions.csv", index=False)

# ---------------------------------------------------------------------------
# Step 3 - Build unified profiles (union-find over merged pairs)
# ---------------------------------------------------------------------------
parent = {r["source_ids"]: r["source_ids"] for r in recs}


def find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


for d in decisions:
    if d["decision"] == "merge":
        parent[find(d["record_a"])] = find(d["record_b"])

clusters = {}
for r in recs:
    clusters.setdefault(find(r["source_ids"]), []).append(r)


# How often each email appears in the person's actual activity (web + support events)
email_activity = events["email"].dropna().value_counts().to_dict()
merge_log = []  # one row per field where merged records disagreed


def survive(group, profile_id):
    """Pick one value per field from a group of records describing one person, keep the
    emails that lose as alternates, and log every disagreement and the rule that settled it."""
    group = sorted(group, key=lambda r: sum(v is not None for v in r.values()), reverse=True)
    out = {f: next((r[f] for r in group if r[f]), None) for f in group[0]}
    rules = {}

    # Email: the address the person actually uses most wins; tie -> record with the fuller first name
    emails = list(dict.fromkeys(r["email"] for r in group if r["email"]))
    if emails:
        name_len = {r["email"]: len(r["first_name"] or "") for r in group if r["email"]}
        emails.sort(key=lambda e: (email_activity.get(e, 0), name_len.get(e, 0)), reverse=True)
        out["email"] = emails[0]
        top, second = email_activity.get(emails[0], 0), email_activity.get(emails[1], 0) if len(emails) > 1 else 0
        rules["email"] = (f"used most in activity ({top} vs {second} events)" if top != second
                          else "same activity; kept the record with the full first name")
    out["alternate_emails"] = "|".join(emails[1:])

    # First name: keep the full form (Jonathan over Jon)
    names = [r["first_name"] for r in group if r["first_name"]]
    if names:
        out["first_name"] = max(names, key=len)
        rules["first_name"] = "kept the full form of the name"

    out["created_at"] = min(r["created_at"] for r in group if r["created_at"])
    rules["created_at"] = "kept the earliest date"
    out["source_ids"] = "|".join(sorted(r["source_ids"] for r in group))
    consents = {r["marketing_opt_in"] for r in group if r["marketing_opt_in"] is not None}
    out["needs_consent_review"] = len(consents) != 1
    out["marketing_opt_in"] = next(iter(consents)) if len(consents) == 1 else None
    rules["marketing_opt_in"] = "records disagree: set to unknown until the customer confirms"

    if len(group) > 1:
        for f in ["email", "phone", "first_name", "last_name", "birth_date", "city", "state",
                  "postal_code", "lifecycle_status", "marketing_opt_in", "created_at"]:
            values = list(dict.fromkeys(str(r[f]) for r in group if r[f] is not None))
            if len(values) > 1:
                kept = "" if out[f] is None else str(out[f])
                merge_log.append({"profile_id": profile_id, "field": f, "kept": kept or "(unknown)",
                                  "set_aside": " | ".join(v for v in values if v != kept),
                                  "rule": rules.get(f, "kept the value from the most complete record"),
                                  "records": out["source_ids"]})
    return out


unified = []
for n, group in enumerate(sorted(clusters.values(), key=lambda g: min(r["source_ids"] for r in g))):
    p = survive(group, f"UP{n + 1:04d}")
    p["profile_id"] = f"UP{n + 1:04d}"
    p["merged_records"] = len(group)
    unified.append(p)
unified = pd.DataFrame(unified)
cols = ["profile_id", "email", "alternate_emails", "phone", "first_name", "last_name", "birth_date", "city", "state",
        "postal_code", "lifecycle_status", "marketing_opt_in", "created_at", "source_ids",
        "merged_records", "needs_consent_review"]
cols += [f["name"] for f in CUSTOM_FIELDS if f["table"] == "profiles" and f["name"] in unified.columns]
unified = unified[cols]

# ---------------------------------------------------------------------------
# Step 4 - Link events to profiles
# ---------------------------------------------------------------------------
email_to_profiles = {}
phone_to_profile = {}
for p in unified.itertuples():
    for sid in p.source_ids.split("|"):
        r = by_id[sid]
        if r["email"]:
            email_to_profiles.setdefault(r["email"], set()).add(p.profile_id)
        if r["phone"]:
            phone_to_profile[r["phone"]] = p.profile_id
first_name_of = dict(zip(unified.profile_id, unified.first_name))

links = []
recovered_emails = {}  # email learned from a support ticket -> profile


def link(ev, profile_id, method):
    links.append({"event_id": ev["event_id"], "profile_id": profile_id, "link_method": method})


# Pass 1: support tickets carry email + phone + name, so resolve them first
for ev in events[events.source_system == "support"].to_dict("records"):
    cands = email_to_profiles.get(ev["email"], set()) if ev["email"] else set()
    if len(cands) == 1:
        link(ev, next(iter(cands)), "email")
    elif len(cands) > 1:  # shared household email: use the name on the ticket to pick
        named = [c for c in cands if first_name_of[c] == ev["first_name"]]
        link(ev, named[0] if len(named) == 1 else None, "email + name" if len(named) == 1 else "ambiguous")
    elif ev["phone"] in phone_to_profile:
        pid = phone_to_profile[ev["phone"]]
        link(ev, pid, "phone (recovered)")
        if ev["email"]:
            recovered_emails[ev["email"]] = pid
    else:
        link(ev, None, "unmatched")

# Fill in emails we learned for profiles that had none
for email, pid in recovered_emails.items():
    idx = unified.index[unified.profile_id == pid][0]
    current = unified.at[idx, "email"]
    if current is None or pd.isna(current) or current == "":  # blank can arrive as None or NaN
        unified.at[idx, "email"] = email
    elif email != current:  # they already have an email: keep the ticket's address as an alternate
        alts = [a for a in str(unified.at[idx, "alternate_emails"] or "").split("|") if a and a != "nan"]
        if email not in alts:
            unified.at[idx, "alternate_emails"] = "|".join(alts + [email])
            merge_log.append({"profile_id": pid, "field": "email", "kept": current, "set_aside": email,
                              "rule": "different email on a support ticket matched by phone; kept as alternate",
                              "records": unified.at[idx, "source_ids"]})
    email_to_profiles.setdefault(email, set()).add(pid)

# Pass 2: web events have only an email
for ev in events[events.source_system == "web"].to_dict("records"):
    cands = email_to_profiles.get(ev["email"], set()) if ev["email"] else set()
    if len(cands) == 1:
        pid = next(iter(cands))
        link(ev, pid, "email (recovered)" if ev["email"] in recovered_emails else "email")
    elif len(cands) > 1:
        link(ev, None, "ambiguous")  # household email, no name on web events
    else:
        link(ev, None, "unmatched")

links = pd.DataFrame(links)
linked_events = events.drop(columns=["email", "phone", "first_name", "last_name"], errors="ignore").merge(links, on="event_id")
event_cols = ["event_id", "profile_id", "event_type", "event_timestamp", "revenue",
              "channel", "source_system", "link_method"]
event_cols += [f["name"] for f in CUSTOM_FIELDS if f["table"] == "events" and f["name"] in linked_events.columns]
linked_events = linked_events[event_cols]

unified.to_csv(OUT / "profiles.csv", index=False)
pd.DataFrame(merge_log, columns=["profile_id", "field", "kept", "set_aside", "rule", "records"]).to_csv(
    OUT / "merge_log.csv", index=False)
linked_events.to_csv(OUT / "events.csv", index=False)

d = pd.DataFrame(decisions)
print(f"Candidate pairs: {len(d)}  ->  " + ", ".join(f"{k}: {v}" for k, v in d.decision.value_counts().items()))
print(f"CRM records: {len(recs)}  ->  unified profiles: {len(unified)}")
print(f"Profiles flagged for consent review: {int(unified.needs_consent_review.sum())}")
print(f"Emails recovered from support tickets: {len(recovered_emails)}")
print(f"Profiles with alternate emails: {int((unified.alternate_emails.fillna('') != '').sum())}")
print(f"Merge log: {len(merge_log)} field disagreements recorded in matched/merge_log.csv\n")
print("Event linking:")
print(links.link_method.value_counts().to_string())
