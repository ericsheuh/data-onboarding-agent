"""
Phase 1 - Synthetic data generator for the Data Onboarding Agent.

What this script does, in order:
  1. Builds a clean "truth" dataset: 500 people (profiles) and their actions (events).
  2. Writes three messy exports from that truth, the way a CRM, a website and a
     helpdesk would each format things, and plants 20 known problems in them.
  3. Writes answer keys so we can automatically score the agent later.

All data is fake (generated with the Faker library). Run it with:
    pip install faker pandas
    python generate_data.py
The same seed always produces the same files, so results are reproducible.
"""

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from faker import Faker

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
SEED = 42
N_PEOPLE = 500
N_WEB_EVENTS = 3000
N_TICKETS = 400
TODAY = datetime(2026, 12, 3, tzinfo=timezone.utc)

random.seed(SEED)
Faker.seed(SEED)
fake = Faker("en_US")

OUT = Path(__file__).parent / "datasets" / "retail"
MESSY = OUT / "files"      # what the "customer" hands us
TRUTH = OUT / "truth"      # what the right answer looks like (agent never sees this)
MESSY.mkdir(parents=True, exist_ok=True)
TRUTH.mkdir(parents=True, exist_ok=True)

STATES = {
    "NY": "New York", "NJ": "New Jersey", "MA": "Massachusetts", "CT": "Connecticut",
    "CA": "California", "TX": "Texas", "IL": "Illinois", "FL": "Florida",
    "WA": "Washington", "GA": "Georgia",
}
ZERO_ZIP_STATES = {"NJ", "MA", "CT"}  # real ZIP codes here start with 0

# Formal first names we can later "nickname" to plant duplicate people
NICKNAMES = {
    "Jonathan": "Jon", "William": "Bill", "Robert": "Bob", "Elizabeth": "Liz",
    "Katherine": "Kate", "Michael": "Mike", "Jennifer": "Jen",
    "Christopher": "Chris", "Daniel": "Dan", "Margaret": "Peggy",
}
DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "icloud.com", "proton.me"]

# Row-level answer key: (issue_id, source_file, source_id) for every planted problem
planted_rows = []


def plant(issue_id, source_file, source_id):
    planted_rows.append({"issue_id": issue_id, "source_file": source_file, "source_id": source_id})


def random_dt(start, end):
    """Random datetime between two datetimes."""
    return start + timedelta(seconds=random.randint(0, int((end - start).total_seconds())))


# ---------------------------------------------------------------------------
# Step 1 - Truth profiles (one row per person)
# ---------------------------------------------------------------------------
used_emails = set()


def make_email(first, last):
    while True:
        email = f"{first}.{last}{random.randint(1, 999)}@{random.choice(DOMAINS)}".lower()
        if email not in used_emails:
            used_emails.add(email)
            return email


def make_phone():
    return f"+1{random.randint(201, 989)}{random.randint(200, 999)}{random.randint(1000, 9999)}"


def make_zip(state):
    if state in ZERO_ZIP_STATES:
        return f"0{random.randint(1000, 9999)}"
    return str(random.randint(10000, 99999))


profiles = []
for i in range(N_PEOPLE):
    first, last = fake.first_name(), fake.last_name()
    state = random.choice(list(STATES))
    created = random_dt(datetime(2022, 1, 1, tzinfo=timezone.utc), datetime(2026, 11, 30, tzinfo=timezone.utc))
    profiles.append({
        "profile_id": f"P{i + 1:04d}",
        "email": None,  # filled below
        "phone": make_phone(),
        "first_name": first,
        "last_name": last,
        "birth_date": fake.date_between(datetime(1955, 1, 1), datetime(2004, 12, 31)).isoformat(),
        "city": fake.city(),
        "state": state,
        "postal_code": make_zip(state),
        "lifecycle_status": random.choices(["lead", "active", "churned"], [25, 60, 15])[0],
        "marketing_opt_in": random.random() < 0.6,
        "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
    })

# Pick people for the special cases up front so planted issues don't overlap
special = random.sample(range(N_PEOPLE), 20)
dup_people = special[:10]                                  # issue 17: appear twice in CRM
household_pairs = [(special[10 + 2 * k], special[11 + 2 * k]) for k in range(5)]  # issue 19

# Duplicate people get a formal first name so their second row can use a nickname
for idx, formal in zip(dup_people, NICKNAMES):
    profiles[idx]["first_name"] = formal

for p in profiles:
    p["email"] = make_email(p["first_name"], p["last_name"])

# Households: two DIFFERENT people sharing one email and address (must NOT be merged)
for a, b in household_pairs:
    pa, pb = profiles[a], profiles[b]
    pb["email"] = pa["email"]
    pb["last_name"] = pa["last_name"]
    pb["city"], pb["state"], pb["postal_code"] = pa["city"], pa["state"], pa["postal_code"]

truth_profiles = pd.DataFrame(profiles)

# ---------------------------------------------------------------------------
# Step 2 - Truth events (one row per action)
# ---------------------------------------------------------------------------
weights = [{"lead": 1, "active": 4, "churned": 2}[p["lifecycle_status"]] for p in profiles]
web_events = []
for i in range(N_WEB_EVENTS):
    p = random.choices(profiles, weights)[0]
    etype = random.choices(["page_view", "email_open", "purchase"], [60, 25, 15])[0]
    created = datetime.strptime(p["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    ts = random_dt(created, TODAY - timedelta(hours=1))
    revenue = None
    if etype == "purchase":
        revenue = round(random.uniform(1000, 2500) if random.random() < 0.1 else random.uniform(12, 450), 2)
    web_events.append({
        "event_id": f"e{i + 1:05d}",
        "profile_id": p["profile_id"],
        "event_type": etype,
        "event_timestamp": ts,
        "revenue": revenue,
        "channel": "email" if etype == "email_open" else random.choice(["web", "app"]),
        "source_system": "web",
    })

tickets = []
for i in range(N_TICKETS):
    p = random.choice(profiles)
    created = datetime.strptime(p["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    tickets.append({
        "event_id": f"T-{5001 + i}",
        "profile_id": p["profile_id"],
        "event_type": "support_ticket",
        "event_timestamp": random_dt(created, TODAY - timedelta(hours=1)),
        "revenue": None,
        "channel": "support",
        "source_system": "support",
    })

profile_by_id = {p["profile_id"]: p for p in profiles}
lineage = []  # which source record belongs to which true person

# ---------------------------------------------------------------------------
# Step 3a - Messy CRM export (crm_contacts.csv)
# ---------------------------------------------------------------------------
F_CRM = "crm_contacts.csv"


def messy_phone(e164):
    d = e164[2:]  # 10 digits
    a, b, c = d[:3], d[3:6], d[6:]
    return random.choice([f"({a}) {b}-{c}", f"{a}-{b}-{c}", f"+1 {a} {b} {c}", d, f"1-{a}-{b}-{c}"])


def messy_state(abbr):
    return random.choice([abbr, STATES[abbr], abbr.lower()])


household_members = {i for pair in household_pairs for i in pair}
protected = set(dup_people) | household_members
blank_email_idx = set(random.sample([i for i in range(N_PEOPLE) if i not in protected], int(N_PEOPLE * 0.15)))
bad_email_idx = set(random.sample([i for i in range(N_PEOPLE) if i not in protected | blank_email_idx], 8))

crm_rows = []
contact_counter = 10001


def crm_row(p, first_name, email):
    global contact_counter
    cid = f"C-{contact_counter}"
    contact_counter += 1
    created = datetime.strptime(p["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    modified = created + timedelta(days=random.randint(0, 300))
    zip_code = p["postal_code"]
    if p["state"] in ZERO_ZIP_STATES and random.random() < 0.6:
        zip_code = zip_code.lstrip("0")
        plant(11, F_CRM, cid)
    status = {"active": random.choice(["Active", "A", "1"]), "lead": "Lead", "churned": "Former"}[p["lifecycle_status"]]
    if random.random() < 0.05:
        opt = ""
        plant(10, F_CRM, cid)
    elif p["marketing_opt_in"]:
        opt = random.choice(["Y", "yes", "1", "TRUE"])
    else:
        opt = random.choice(["N", "no", "0", "FALSE"])
    lineage.append({"source_file": F_CRM, "source_id": cid, "true_profile_id": p["profile_id"]})
    return {
        "Contact_ID": cid,
        "First": first_name,
        "Last": p["last_name"],
        "Email_Address": email,
        "Mobile": messy_phone(p["phone"]),
        "DOB": datetime.fromisoformat(p["birth_date"]).strftime("%m/%d/%Y"),
        "City": p["city"],
        "State": messy_state(p["state"]),
        "Field_7": zip_code,
        "Status": status,
        "Opt_In": opt,
        "Created": created.strftime("%m/%d/%Y %H:%M"),
        "Last_Modified": modified.strftime("%m/%d/%Y %H:%M"),
    }


for i, p in enumerate(profiles):
    email = p["email"]
    if i in blank_email_idx:
        email = ""
    elif i in bad_email_idx:
        email = email.replace("@", "") if random.random() < 0.5 else email.split("@")[0] + "@gmial.com"
    row = crm_row(p, p["first_name"], email)
    if i in blank_email_idx:
        plant(12, F_CRM, row["Contact_ID"])
    if i in bad_email_idx:
        plant(14, F_CRM, row["Contact_ID"])
    crm_rows.append(row)

# Issue 17: same person entered twice, with a nickname and a differently formatted phone
for k, i in enumerate(dup_people):
    p = profiles[i]
    nick = NICKNAMES[p["first_name"]]
    alt_email = "" if k < 5 else f"{nick}{p['last_name']}{random.randint(1, 99)}@{random.choice(DOMAINS)}".lower()
    row = crm_row(p, nick, alt_email)
    plant(17, F_CRM, row["Contact_ID"])
    crm_rows.append(row)

for a, b in household_pairs:
    for idx in (a, b):
        cid = next(r["Contact_ID"] for r in crm_rows if r["Email_Address"] == profiles[idx]["email"]
                   and r["First"] == profiles[idx]["first_name"])
        plant(19, F_CRM, cid)

random.shuffle(crm_rows)
crm = pd.DataFrame(crm_rows)
crm.to_csv(MESSY / F_CRM, index=False)

# ---------------------------------------------------------------------------
# Step 3b - Messy web events export (web_events.csv)
# ---------------------------------------------------------------------------
F_WEB = "web_events.csv"
EVT_NAMES = {"page_view": "pageview", "email_open": "email_opened", "purchase": "order_completed"}


def messy_case(email):
    r = random.random()
    if r < 0.15:
        return email.upper()
    if r < 0.30:
        return email.capitalize()
    return email


web_rows = []
truth_events = []
for e in web_events:
    p = profile_by_id[e["profile_id"]]
    email = messy_case(p["email"])
    if email != p["email"]:
        plant(18, F_WEB, e["event_id"])
    ts = e["event_timestamp"]
    amount = "" if e["revenue"] is None else f"${e['revenue']:,.2f}"
    if e["revenue"] is not None:
        plant(8, F_WEB, e["event_id"])
    web_rows.append({
        "event_id": e["event_id"], "user_email": email, "evt": EVT_NAMES[e["event_type"]],
        "ts": int(ts.timestamp()), "amount": amount,
        "device": "mobile" if e["channel"] == "app" else random.choice(["desktop", "mobile"]),
    })
    lineage.append({"source_file": F_WEB, "source_id": e["event_id"], "true_profile_id": e["profile_id"]})
    truth_events.append(e)

# Issue 15: timestamps in the future
for r in random.sample(web_rows, 25):
    r["ts"] = int(random_dt(TODAY + timedelta(days=30), TODAY + timedelta(days=400)).timestamp())
    plant(15, F_WEB, r["event_id"])

# Issue 16: negative purchase amounts with no refund flag
purchases = [r for r in web_rows if r["evt"] == "order_completed"]
for r in random.sample(purchases, 12):
    r["amount"] = "-" + r["amount"]
    plant(16, F_WEB, r["event_id"])

# Issue 13: events from emails that match no one
for k in range(60):
    eid = f"e{N_WEB_EVENTS + k + 1:05d}"
    web_rows.append({
        "event_id": eid, "user_email": f"{fake.user_name()}{random.randint(1, 999)}@{random.choice(DOMAINS)}",
        "evt": "pageview", "ts": int(random_dt(TODAY - timedelta(days=200), TODAY).timestamp()),
        "amount": "", "device": random.choice(["desktop", "mobile"]),
    })
    lineage.append({"source_file": F_WEB, "source_id": eid, "true_profile_id": ""})
    plant(13, F_WEB, eid)

random.shuffle(web_rows)
pd.DataFrame(web_rows).to_csv(MESSY / F_WEB, index=False)

# ---------------------------------------------------------------------------
# Step 3c - Messy support tickets export (support_tickets.csv)
# ---------------------------------------------------------------------------
F_SUP = "support_tickets.csv"
bad_ticket_ids = set(random.sample([t["event_id"] for t in tickets], 6))
sensitive_ticket_ids = set(random.sample([t["event_id"] for t in tickets if t["event_id"] not in bad_ticket_ids], 15))

sup_rows = []
for t in tickets:
    p = profile_by_id[t["profile_id"]]
    email = messy_case(p["email"])
    if email != p["email"]:
        plant(18, F_SUP, t["event_id"])
    if t["event_id"] in bad_ticket_ids:
        email = email.replace("@", " at ")
        plant(14, F_SUP, t["event_id"])
    notes = fake.sentence(nb_words=12)
    if t["event_id"] in sensitive_ticket_ids:
        dob = datetime.fromisoformat(p["birth_date"]).strftime("%m/%d/%Y")
        notes = f"Verified identity. Customer DOB {dob}, callback number {messy_phone(p['phone'])}. {notes}"
        plant(20, F_SUP, t["event_id"])
    sup_rows.append({
        "ticket_id": t["event_id"],
        "requester": email,
        "requester_name": f"{p['first_name']} {p['last_name']}",
        "requester_phone": messy_phone(p["phone"]),
        "created": t["event_timestamp"].strftime("%b %d, %Y %I:%M %p"),
        "category": random.choice(["Billing", "Shipping", "Account", "Product question"]),
        "notes": notes,
    })
    lineage.append({"source_file": F_SUP, "source_id": t["event_id"], "true_profile_id": t["profile_id"]})
    truth_events.append(t)

random.shuffle(sup_rows)
pd.DataFrame(sup_rows).to_csv(MESSY / F_SUP, index=False)

# File-wide issues: every row in these files carries the problem
for r in crm_rows:
    plant(1, F_CRM, r["Contact_ID"]); plant(2, F_CRM, r["Contact_ID"]); plant(3, F_CRM, r["Contact_ID"])
    plant(4, F_CRM, r["Contact_ID"]); plant(5, F_CRM, r["Contact_ID"]); plant(9, F_CRM, r["Contact_ID"])
    if r["State"] != r["State"].upper() or len(r["State"]) > 2:
        plant(6, F_CRM, r["Contact_ID"])
    plant(7, F_CRM, r["Contact_ID"])
    if r["Opt_In"]:
        plant(10, F_CRM, r["Contact_ID"])
for r in web_rows:
    plant(1, F_WEB, r["event_id"]); plant(5, F_WEB, r["event_id"])
for r in sup_rows:
    plant(1, F_SUP, r["ticket_id"]); plant(2, F_SUP, r["ticket_id"])
    plant(5, F_SUP, r["ticket_id"]); plant(7, F_SUP, r["ticket_id"])

# ---------------------------------------------------------------------------
# Step 4 - Truth files and answer keys
# ---------------------------------------------------------------------------
truth_profiles.to_csv(TRUTH / "profiles.csv", index=False)

# Clean events: drop the ones that are invalid (future dates, negative amounts)
invalid = {r["source_id"] for r in planted_rows if r["issue_id"] in (15, 16)}
te = pd.DataFrame(truth_events)
te = te[~te["event_id"].isin(invalid)].copy()
te["event_timestamp"] = te["event_timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
te.to_csv(TRUTH / "events.csv", index=False)

pd.DataFrame(lineage).to_csv(TRUTH / "record_lineage.csv", index=False)

planted = pd.DataFrame(planted_rows).drop_duplicates()
planted.to_csv(TRUTH / "planted_rows.csv", index=False)

mapping_key = [
    (F_CRM, "Contact_ID", "source_ids"), (F_CRM, "First", "first_name"), (F_CRM, "Last", "last_name"),
    (F_CRM, "Email_Address", "email"), (F_CRM, "Mobile", "phone"), (F_CRM, "DOB", "birth_date"),
    (F_CRM, "City", "city"), (F_CRM, "State", "state"), (F_CRM, "Field_7", "postal_code"),
    (F_CRM, "Status", "lifecycle_status"), (F_CRM, "Opt_In", "marketing_opt_in"),
    (F_CRM, "Created", "created_at"), (F_CRM, "Last_Modified", "ignore"),
    (F_WEB, "event_id", "event_id"), (F_WEB, "user_email", "email"),
    (F_WEB, "evt", "event_type"), (F_WEB, "ts", "event_timestamp"), (F_WEB, "amount", "revenue"),
    (F_WEB, "device", "ignore"),
    (F_SUP, "ticket_id", "event_id"), (F_SUP, "requester", "email"),
    (F_SUP, "requester_name", "split:first_name,last_name"), (F_SUP, "requester_phone", "phone"),
    (F_SUP, "created", "event_timestamp"), (F_SUP, "category", "ignore"),
    (F_SUP, "notes", "ignore"),
]
# Note: in the web and support files, "email" is the join key that links each event to a profile.
pd.DataFrame(mapping_key, columns=["source_file", "source_column", "target_field"]).to_csv(
    TRUTH / "mapping_key.csv", index=False)

ISSUES = [
    (1, "Field mapping", "Email is named Email_Address / user_email / requester", "All", "High"),
    (2, "Field mapping", "Phone is named Mobile / requester_phone", "CRM, support", "Medium"),
    (3, "Field mapping", "Column Field_7 is actually postal code", "CRM", "Medium"),
    (4, "Field mapping", "Two candidates for created_at (Created vs Last_Modified)", "CRM", "Medium"),
    (5, "Values", "Dates in 3 formats (MM/DD/YYYY, Unix epoch, 'Dec 03, 2026 01:15 PM')", "All", "High"),
    (6, "Values", "State spelled out, abbreviated or lowercase", "CRM", "Low"),
    (7, "Values", "Phone numbers in mixed formats", "CRM, support", "Medium"),
    (8, "Values", "Revenue stored as text with $ and commas", "Web", "High"),
    (9, "Values", "Status as Active / A / 1 / Lead / Former", "CRM", "Medium"),
    (10, "Values", "Opt-in as Y / yes / 1 / TRUE / N / no / 0 / FALSE / blank", "CRM", "High (consent)"),
    (11, "Values", "Postal codes missing leading zero", "CRM", "Low"),
    (12, "Completeness", "CRM rows with no email", "CRM", "High (can't match)"),
    (13, "Completeness", "Events whose email matches no one", "Web", "Medium"),
    (14, "Validity", "Malformed emails (missing @, 'gmial.com', ' at ')", "CRM, support", "Medium"),
    (15, "Validity", "Event timestamps in the future", "Web", "Medium"),
    (16, "Validity", "Negative purchase amounts with no refund flag", "Web", "Medium"),
    (17, "Duplicates", "Same person twice in CRM (nickname, same phone)", "CRM", "High"),
    (18, "Duplicates", "Same person across files with email case differences", "Web, support", "High"),
    (19, "Duplicates", "Two different people sharing a household email (do NOT merge)", "CRM", "High (false merge)"),
    (20, "Sensitive data", "Support notes containing DOB and phone number", "Support", "High (privacy)"),
]
counts = planted.groupby("issue_id").size()
key = pd.DataFrame(ISSUES, columns=["issue_id", "category", "issue", "files", "severity"])
key["affected_rows"] = key["issue_id"].map(counts).fillna(0).astype(int)
key.to_csv(TRUTH / "answer_key.csv", index=False)

# Generic answer-key files used by score.py (shared format across all sample datasets)
ISSUE_TO_CHECK = {5: "date_format", 6: "state_format", 7: "phone_format", 8: "revenue_text", 9: "status_code",
                  11: "zip_leading_zero", 12: "email_missing", 14: "email_invalid", 15: "timestamp_future",
                  16: "revenue_negative", 20: "sensitive_in_notes"}
pc = planted[planted.issue_id.isin(ISSUE_TO_CHECK)].copy()
pc["check"] = pc.issue_id.map(ISSUE_TO_CHECK)
blank_opt = planted[(planted.issue_id == 10)].merge(
    pd.DataFrame({"source_id": crm[crm.Opt_In == ""].Contact_ID}), on="source_id")
blank_opt = blank_opt.assign(check="opt_in_blank")
coded_opt = pd.DataFrame({"source_file": F_CRM, "source_id": crm[crm.Opt_In != ""].Contact_ID, "check": "opt_in_code"})
pd.concat([pc[["check", "source_file", "source_id"]], blank_opt[["check", "source_file", "source_id"]],
           coded_opt]).drop_duplicates().to_csv(TRUTH / "planted_checks.csv", index=False)
pd.DataFrame([(F_CRM, "Field_7"), (F_CRM, "Created"), (F_CRM, "Last_Modified")],
             columns=["source_file", "source_column"]).to_csv(TRUTH / "tricky_columns.csv", index=False)
import json
(OUT / "sources.json").write_text(json.dumps({
    "name": "Retail / CDP (sample)",
    "description": "An online retailer: CRM contacts, website events and helpdesk tickets.",
    "files": [{"file": F_CRM, "role": "people"}, {"file": F_WEB, "role": "events"},
              {"file": F_SUP, "role": "events"}]}, indent=2))

print("Messy files:")
for f in (F_CRM, F_WEB, F_SUP):
    print(f"  {f:22s} {len(pd.read_csv(MESSY / f)):>5,} rows")
print(f"Truth: {len(truth_profiles)} profiles, {len(te):,} clean events")
print("\nAnswer key:")
print(key[["issue_id", "category", "affected_rows", "severity"]].to_string(index=False))
