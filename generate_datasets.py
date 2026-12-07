"""
Sample datasets for three more industries, built the same way as the retail sample:
clean truth first, then messy exports with planted problems, plus an answer key.

  edtech  - a school district: SIS student records, LMS user accounts, LMS activity
  adtech  - an advertiser: CRM audience list, online conversions (hashed emails), store sales
  health  - two clinics: patient records from each system, appointments

Each dataset folder gets:
  files/               the messy exports (what the "customer" sends)
  sources.json         name, description, and which files hold people vs. events
  schema_template.json custom fields a client in this industry would want
  truth/               mapping_key, tricky_columns, planted_checks, record_lineage

All data is fake (Faker, fixed seeds). Run:  python generate_datasets.py
"""

import hashlib
import json
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from faker import Faker

ROOT = Path(__file__).parent / "datasets"
TODAY = datetime(2026, 12, 3, tzinfo=timezone.utc)
DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "icloud.com", "proton.me"]
STATE_NAMES = {"NY": "New York", "NJ": "New Jersey", "MA": "Massachusetts", "CT": "Connecticut",
               "PA": "Pennsylvania", "IL": "Illinois", "CA": "California", "TX": "Texas"}
NICK = {"Jonathan": "Jon", "William": "Bill", "Robert": "Bob", "Elizabeth": "Liz", "Katherine": "Kate",
        "Michael": "Mike", "Jennifer": "Jen", "Christopher": "Chris", "Daniel": "Dan", "Margaret": "Peggy",
        "Alexander": "Alex", "Samantha": "Sam", "Benjamin": "Ben", "Nicholas": "Nick", "Rebecca": "Becky"}


class Dataset:
    """Collects files and the answer key for one sample dataset."""

    def __init__(self, key, name, description, seed):
        self.key, self.name, self.description = key, name, description
        self.dir = ROOT / key
        (self.dir / "files").mkdir(parents=True, exist_ok=True)
        (self.dir / "truth").mkdir(parents=True, exist_ok=True)
        self.rng = random.Random(seed)
        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)
        self.files, self.planted, self.lineage, self.mapping, self.tricky = [], [], [], [], []
        self.used_emails = set()

    # --- helpers -------------------------------------------------------------
    def plant(self, check, file, sid):
        self.planted.append({"check": check, "source_file": file, "source_id": sid})

    def lineage_row(self, file, sid, true_id):
        self.lineage.append({"source_file": file, "source_id": sid, "true_profile_id": true_id})

    def email(self, first, last, domain=None):
        while True:
            e = f"{first}.{last}{self.rng.randint(1, 999)}@{domain or self.rng.choice(DOMAINS)}".lower()
            e = e.replace(" ", "").replace("'", "")
            if e not in self.used_emails:
                self.used_emails.add(e)
                return e

    def phone(self):
        return f"+1{self.rng.randint(201, 989)}{self.rng.randint(200, 999)}{self.rng.randint(1000, 9999)}"

    def messy_phone(self, e164):
        d = e164[2:]
        a, b, c = d[:3], d[3:6], d[6:]
        return self.rng.choice([f"({a}) {b}-{c}", f"{a}-{b}-{c}", f"{a}.{b}.{c}", f"+1 {a} {b} {c}", d])

    def date_between(self, start, end):
        return start + timedelta(days=self.rng.randint(0, (end - start).days))

    def dt_between(self, start, end):
        return start + timedelta(seconds=self.rng.randint(0, int((end - start).total_seconds())))

    def save(self, file, rows, role, mapping, id_col):
        """Write a messy file and record its mapping key."""
        df = pd.DataFrame(rows)
        self.rng.shuffle(rows)
        pd.DataFrame(rows, columns=df.columns).to_csv(self.dir / "files" / file, index=False)
        self.files.append({"file": file, "role": role})
        self.mapping += [{"source_file": file, "source_column": c, "target_field": t} for c, t in mapping.items()]
        return df

    def write(self, custom_fields):
        t = self.dir / "truth"
        pd.DataFrame(self.mapping).to_csv(t / "mapping_key.csv", index=False)
        pd.DataFrame(self.tricky, columns=["source_file", "source_column"]).to_csv(t / "tricky_columns.csv", index=False)
        pd.DataFrame(self.planted).drop_duplicates().to_csv(t / "planted_checks.csv", index=False)
        pd.DataFrame(self.lineage).to_csv(t / "record_lineage.csv", index=False)
        (self.dir / "sources.json").write_text(json.dumps(
            {"name": self.name, "description": self.description, "files": self.files}, indent=2))
        (self.dir / "schema_template.json").write_text(json.dumps({"fields": custom_fields}, indent=2))
        counts = pd.DataFrame(self.planted).drop_duplicates().check.value_counts()
        print(f"\n== {self.name}")
        for f in self.files:
            n = len(pd.read_csv(self.dir / "files" / f["file"]))
            print(f"  {f['file']:28s} {f['role']:7s} {n:>6,} rows")
        print("  planted: " + ", ".join(f"{k} {v}" for k, v in counts.items()))


# =============================================================================
# Ed tech: school district
# =============================================================================
def edtech():
    ds = Dataset("edtech", "Ed tech: school district (sample)",
                 "Lincoln Unified: student records from the SIS, LMS accounts and LMS activity.", seed=101)
    rng, fake = ds.rng, ds.fake
    schools = ["Lincoln Elementary", "Roosevelt Middle", "Jefferson High"]
    grades = ["K"] + [str(g) for g in range(1, 13)]

    # Families: guardians share phone/email across siblings; some siblings are twins
    students = []
    sid = 0
    for fam in range(200):
        last = fake.last_name()
        g_phone, g_email = ds.phone(), ds.email(fake.first_name(), last)
        kids = rng.choices([1, 2, 3], [60, 32, 8])[0]
        twins = fam % 40 == 0 or fam % 40 == 7  # 10 twin pairs
        base_dob = ds.date_between(date(2008, 9, 1), date(2020, 8, 31))
        for k in range(2 if twins else kids):
            sid += 1
            first = fake.first_name() if not (k == 0 and sid % 23 == 0) else rng.choice(list(NICK))
            dob = base_dob if twins else ds.date_between(date(2008, 9, 1), date(2020, 8, 31))
            age = (date(2026, 9, 1) - dob).days // 365
            students.append({
                "true_id": f"STU{sid:04d}", "first": first, "last": last, "dob": dob,
                "grade": grades[max(0, min(12, age - 5))], "school": schools[0 if age < 11 else 1 if age < 14 else 2],
                "email": ds.email(first, last, "lincolnusd.org"), "g_phone": g_phone, "g_email": g_email,
                "status": rng.choices(["enrolled", "withdrawn", "pre-reg"], [86, 9, 5])[0],
                "entry": ds.date_between(date(2014, 8, 15), date(2026, 9, 1)), "consent": rng.random() < 0.7,
                "twin": twins,
            })
    twin_ids = [s["true_id"] for s in students if s["twin"]]

    # --- SIS export (people) ------------------------------------------------
    F = "sis_students.csv"
    grade_fmt = lambda g: rng.choice([g, f"Grade {g}", f"{g}th" if g not in ("K", "1", "2", "3") else g]) if g != "K" else rng.choice(["K", "Kindergarten", "KG"])
    status_fmt = {"enrolled": ["Enrolled", "E", "Active"], "withdrawn": ["Withdrawn", "W"], "pre-reg": ["Pre-Reg", "Pending"]}
    rows, n = [], 10000
    dup_pool = rng.sample([s for s in students if not s["twin"]], 8)
    for s in students + dup_pool:
        n += 1
        rid = f"S{n}"
        dup = n > 10000 + len(students)
        first = NICK.get(s["first"], s["first"]) if dup and s["first"] in NICK else s["first"]
        email = s["email"]
        if not dup and rng.random() < 0.10:
            email = ""
            ds.plant("email_missing", F, rid)
        elif not dup and rng.random() < 0.02:
            email = email.replace("@", "")
            ds.plant("email_invalid", F, rid)
        consent = ("Y" if s["consent"] else "N") if rng.random() > 0.06 else ""
        ds.plant("opt_in_code" if consent else "opt_in_blank", F, rid)
        st = rng.choice(status_fmt[s["status"]])
        if st != s["status"]:
            ds.plant("status_code", F, rid)
        rows.append({"StudentID": rid, "Stu_First": first, "Stu_Last": s["last"],
                     "Birthdate": s["dob"].strftime("%m/%d/%Y"), "Grade_Lvl": grade_fmt(s["grade"]),
                     "School_Name": s["school"], "Student_Email": email,
                     "Guardian_Phone": ds.messy_phone(s["g_phone"]), "Guardian_Email": s["g_email"],
                     "Enroll_Status": st, "Entry_Date": s["entry"].strftime("%Y-%m-%d"), "Comms_Consent": consent})
        ds.plant("date_format", F, rid)
        ds.plant("phone_format", F, rid)
        ds.lineage_row(F, rid, s["true_id"])
    ds.save(F, rows, "people", {
        "StudentID": "source_ids", "Stu_First": "first_name", "Stu_Last": "last_name", "Birthdate": "birth_date",
        "Grade_Lvl": "grade_level", "School_Name": "school", "Student_Email": "email",
        "Guardian_Phone": "phone", "Guardian_Email": "ignore", "Enroll_Status": "lifecycle_status",
        "Entry_Date": "created_at", "Comms_Consent": "marketing_opt_in"}, "StudentID")
    ds.tricky += [(F, "Guardian_Phone"), (F, "Guardian_Email")]

    # --- LMS user accounts (people) -----------------------------------------
    F2 = "lms_users.csv"
    rows, lms_id = [], {}
    for i, s in enumerate(rng.sample(students, int(len(students) * 0.85))):
        uid = f"u{5000 + i}"
        lms_id[s["true_id"]] = uid
        if rng.random() < 0.5:
            name = f"{s['last']}, {s['first']}"
            ds.plant("name_format", F2, uid)
        else:
            name = f"{s['first']} {s['last']}"
        email = s["email"].upper() if rng.random() < 0.2 else s["email"]
        rows.append({"user_id": uid, "display_name": name, "login_email": email,
                     "dob": s["dob"].strftime("%Y-%m-%d"),
                     "account_created": ds.dt_between(datetime(2020, 8, 1, tzinfo=timezone.utc), TODAY).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "role": "student"})
        ds.lineage_row(F2, uid, s["true_id"])
    ds.save(F2, rows, "people", {
        "user_id": "source_ids", "display_name": "split:first_name,last_name", "login_email": "email",
        "dob": "birth_date", "account_created": "created_at", "role": "ignore"}, "user_id")
    ds.tricky += [(F2, "display_name")]

    # --- LMS activity (events, linked by user_ref -> LMS user_id) ------------
    F3 = "lms_activity.csv"
    actions = ["Logged In", "assignment_submitted", "QuizCompleted", "viewed_page", "Video Watched"]
    rows, aid = [], 700000
    for _ in range(2400):
        s = rng.choice([s for s in students if s["true_id"] in lms_id])
        aid += 1
        when = ds.dt_between(datetime(2026, 8, 25, tzinfo=timezone.utc), TODAY - timedelta(hours=1))
        rid = f"A{aid}"
        if rng.random() < 0.006:
            when = TODAY + timedelta(days=rng.randint(30, 300))
            ds.plant("timestamp_future", F3, rid)
        local = when.astimezone(timezone(timedelta(hours=-5)))
        rows.append({"activity_id": rid, "user_ref": lms_id[s["true_id"]], "action": rng.choice(actions),
                     "occurred_at": local.strftime("%Y-%m-%dT%H:%M:%S%z"), "minutes_active": rng.randint(1, 90)})
        ds.plant("date_format", F3, rid)
        ds.lineage_row(F3, rid, s["true_id"])
    for _ in range(25):  # activity from accounts that aren't in the user export
        aid += 1
        rows.append({"activity_id": f"A{aid}", "user_ref": f"u{rng.randint(9000, 9999)}", "action": "Logged In",
                     "occurred_at": ds.dt_between(datetime(2026, 9, 1, tzinfo=timezone.utc), TODAY).astimezone(
                         timezone(timedelta(hours=-5))).strftime("%Y-%m-%dT%H:%M:%S%z"), "minutes_active": 3})
        ds.lineage_row(F3, f"A{aid}", "")
    ds.save(F3, rows, "events", {
        "activity_id": "event_id", "user_ref": "person_ref", "action": "event_type",
        "occurred_at": "event_timestamp", "minutes_active": "ignore"}, "activity_id")
    ds.tricky += [(F3, "user_ref")]

    ds.write([{"name": "grade_level", "table": "profiles", "type": "text", "description": "Student's grade (K-12)"},
              {"name": "school", "table": "profiles", "type": "text", "description": "School the student attends"}])
    print(f"  twin pairs (must stay separate): {len(twin_ids) // 2}; re-enrolled duplicates: {len(dup_pool)}")


# =============================================================================
# Ad tech: advertiser audience onboarding
# =============================================================================
def adtech():
    ds = Dataset("adtech", "Ad tech: advertiser audience (sample)",
                 "Northwind Outdoor: CRM audience list, online conversions with hashed emails, and in-store sales.",
                 seed=202)
    rng, fake = ds.rng, ds.fake
    sha = lambda e: hashlib.sha256(e.encode()).hexdigest()
    people = []
    for i in range(420):
        first, last = fake.first_name(), fake.last_name()
        st = rng.choice(list(STATE_NAMES))
        people.append({"true_id": f"CUS{i + 1:04d}", "first": first, "last": last, "email": ds.email(first, last),
                       "phone": ds.phone(), "state": st,
                       "zip": f"0{rng.randint(1000, 9999)}" if st in ("NJ", "MA", "CT") else str(rng.randint(10000, 99999)),
                       "consent": rng.random() < 0.65, "tier": rng.choice(["Gold", "Silver", "Bronze", "None"]),
                       "signup": ds.date_between(date(2021, 1, 1), date(2026, 11, 1))})

    # --- CRM audience (people) ----------------------------------------------
    F = "crm_audience.csv"
    rows, n = [], 30000
    dups = rng.sample(people, 10)
    no_email = set()
    for idx, p in enumerate(people + dups):
        n += 1
        rid = f"CUST-{n}"
        dup = idx >= len(people)
        email = p["email"].upper() if dup and rng.random() < 0.5 else p["email"]
        if not dup and rng.random() < 0.08:
            email = ""
            no_email.add(p["true_id"])
            ds.plant("email_missing", F, rid)
        elif not dup and rng.random() < 0.02:
            email = email.split("@")[0] + "@gmial.com"
            ds.plant("email_invalid", F, rid)
        consent = rng.choice(["granted", "Opted In", "yes"] if p["consent"] else ["denied", "Opted Out", "no"])
        if rng.random() < 0.06:
            consent = ""
        ds.plant("opt_in_code" if consent else "opt_in_blank", F, rid)
        zipc = p["zip"]
        if p["state"] in ("NJ", "MA", "CT") and rng.random() < 0.5:
            zipc = zipc.lstrip("0")
            ds.plant("zip_leading_zero", F, rid)
        elif rng.random() < 0.15:
            zipc = f"{zipc}-{rng.randint(1000, 9999)}"
        state = rng.choice([p["state"], STATE_NAMES[p["state"]], p["state"].lower()])
        if state != p["state"]:
            ds.plant("state_format", F, rid)
        rows.append({"Customer ID": rid, "E-mail": email, "First Name": p["first"], "Last Name": p["last"],
                     "Mobile #": ds.messy_phone(p["phone"]), "Zip/Postal": zipc, "State/Province": state,
                     "Marketing Consent": consent, "Signup Date": p["signup"].strftime("%d-%b-%Y"),
                     "Loyalty Tier": p["tier"]})
        ds.plant("phone_format", F, rid)
        ds.plant("date_format", F, rid)
        ds.lineage_row(F, rid, p["true_id"])
    ds.save(F, rows, "people", {
        "Customer ID": "source_ids", "E-mail": "email", "First Name": "first_name", "Last Name": "last_name",
        "Mobile #": "phone", "Zip/Postal": "postal_code", "State/Province": "state",
        "Marketing Consent": "marketing_opt_in", "Signup Date": "created_at", "Loyalty Tier": "loyalty_tier"},
        "Customer ID")
    ds.tricky += [(F, "Marketing Consent")]

    # --- Online conversions (events, hashed emails) ---------------------------
    F2 = "conversions.csv"
    rows, cid = [], 800000
    names = {"purchase": ["Purchase", "purchase"], "add_to_cart": ["AddToCart", "add_to_cart"], "lead": ["Lead"]}
    for _ in range(1800):
        p = rng.choice(people)
        cid += 1
        rid = f"CNV-{cid}"
        kind = rng.choices(list(names), [35, 50, 15])[0]
        email_for_hash = p["email"]
        if rng.random() < 0.02:  # advertiser hashed the raw, un-normalized email: hash won't match
            email_for_hash = f" {p['email'].upper()} "
        h = sha(email_for_hash)
        if rng.random() < 0.006:
            h = h[:-1]
            ds.plant("hash_invalid", F2, rid)
        when = ds.dt_between(datetime(2026, 6, 1, tzinfo=timezone.utc), TODAY - timedelta(hours=1))
        if rng.random() < 0.008:
            when = TODAY + timedelta(days=rng.randint(20, 200))
            ds.plant("timestamp_future", F2, rid)
        value = ""
        if kind == "purchase":
            amt = round(rng.uniform(15, 600), 2)
            if rng.random() < 0.02:
                amt = -amt
                ds.plant("revenue_negative", F2, rid)
            value = f"USD {amt:,.2f}"
            ds.plant("revenue_text", F2, rid)
        rows.append({"conversion_id": rid, "hashed_email": h, "event_name": rng.choice(names[kind]),
                     "event_time": when.strftime("%Y-%m-%d %H:%M:%S"), "value": value,
                     "device": rng.choice(["mobile", "desktop", "tablet"])})
        ds.plant("date_format", F2, rid)
        ds.lineage_row(F2, rid, p["true_id"] if email_for_hash == p["email"] and len(h) == 64 else p["true_id"])
    for _ in range(120):  # conversions from people not in the CRM list
        cid += 1
        rows.append({"conversion_id": f"CNV-{cid}", "hashed_email": sha(f"visitor{cid}@{rng.choice(DOMAINS)}"),
                     "event_name": "AddToCart", "event_time": ds.dt_between(datetime(2026, 6, 1, tzinfo=timezone.utc),
                                                                            TODAY).strftime("%Y-%m-%d %H:%M:%S"),
                     "value": "", "device": rng.choice(["mobile", "desktop"])})
        ds.lineage_row(F2, f"CNV-{cid}", "")
    ds.save(F2, rows, "events", {
        "conversion_id": "event_id", "hashed_email": "email_sha256", "event_name": "event_type",
        "event_time": "event_timestamp", "value": "revenue", "device": "device"}, "conversion_id")
    ds.tricky += [(F2, "hashed_email")]

    # --- In-store sales (events, phone only) ----------------------------------
    F3 = "store_sales.csv"
    rows, sid = [], 50000
    for _ in range(300):
        p = rng.choice(people)
        sid += 1
        rid = f"POS{sid}"
        amt = round(rng.uniform(10, 400), 2)
        rows.append({"receipt_no": rid, "customer_phone": ds.messy_phone(p["phone"]),
                     "store": rng.choice(["Denver Flagship", "Boulder", "Online Pickup"]),
                     "total": f"${amt:,.2f}", "sold_at": ds.dt_between(datetime(2026, 6, 1, tzinfo=timezone.utc),
                                                                       TODAY - timedelta(hours=1)).strftime("%m/%d/%Y %H:%M")})
        ds.plant("phone_format", F3, rid)
        ds.plant("revenue_text", F3, rid)
        ds.plant("date_format", F3, rid)
        ds.lineage_row(F3, rid, p["true_id"])
    ds.save(F3, rows, "events", {
        "receipt_no": "event_id", "customer_phone": "phone", "store": "ignore", "total": "revenue",
        "sold_at": "event_timestamp"}, "receipt_no")

    ds.write([{"name": "loyalty_tier", "table": "profiles", "type": "text", "description": "Gold / Silver / Bronze"},
              {"name": "device", "table": "events", "type": "text", "description": "Device of the conversion"}])
    print(f"  re-entered customers (duplicates): {len(dups)}; customers with no CRM email: {len(no_email)}")


# =============================================================================
# Health tech: two clinics
# =============================================================================
def health():
    ds = Dataset("health", "Health tech: multi-clinic patients (sample)",
                 "Riverside Health: patient records from two clinics' systems, plus appointments.", seed=303)
    rng, fake = ds.rng, ds.fake
    plans = ["Aetna PPO", "BlueCross HMO", "Medicare", "Medicaid", "UnitedHealth PPO", "Self-pay"]
    patients = []
    for i in range(360):
        first, last = fake.first_name(), fake.last_name()
        dob = ds.date_between(date(1932, 1, 1), date(2015, 12, 31))
        patients.append({"true_id": f"PAT{i + 1:04d}", "first": first, "last": last, "dob": dob,
                         "phone": ds.phone(), "email": ds.email(first, last), "plan": rng.choice(plans),
                         "consent": rng.random() < 0.6})
    # Juniors: same name and phone as a parent, born 25+ years later (must stay separate)
    juniors = []
    for p in rng.sample([p for p in patients if p["dob"].year < 1985], 6):
        juniors.append({**p, "true_id": p["true_id"] + "J", "dob": ds.date_between(
            date(p["dob"].year + 25, 1, 1), date(min(p["dob"].year + 40, 2012), 12, 31)),
            "email": ds.email(p["first"], p["last"]), "consent": rng.random() < 0.6})
    everyone = patients + juniors
    rng.shuffle(everyone)
    in_a = everyone[: int(len(everyone) * 0.65)]
    in_b = everyone[int(len(everyone) * 0.45):]  # ~20% overlap: seen at both clinics

    # --- Clinic A (people) ----------------------------------------------------
    F = "clinic_a_patients.csv"
    rows, mrn_of = [], {}
    for i, p in enumerate(in_a):
        rid = f"A{100000 + i}"
        mrn_of[p["true_id"]] = rid
        yy = p["dob"].strftime("%m/%d/%y")
        if datetime.strptime(yy, "%m/%d/%y").date() > TODAY.date():
            ds.plant("century_fixed", F, rid)
        email = p["email"] if rng.random() > 0.12 else ""
        if not email:
            ds.plant("email_missing", F, rid)
        consent = ("Y" if p["consent"] else "N") if rng.random() > 0.05 else ""
        ds.plant("opt_in_code" if consent else "opt_in_blank", F, rid)
        rows.append({"MRN": rid, "Pt_Name": f"{p['last']}, {p['first']}", "DOB": yy,
                     "Sex": rng.choice(["F", "M"]), "Phone": ds.messy_phone(p["phone"]), "Email": email,
                     "Plan": p["plan"], "Portal_Consent": consent,
                     "Registered": ds.date_between(date(2015, 1, 1), date(2026, 10, 1)).strftime("%Y-%m-%d")})
        ds.plant("name_format", F, rid)
        ds.plant("date_format", F, rid)
        ds.plant("phone_format", F, rid)
        ds.lineage_row(F, rid, p["true_id"])
    ds.save(F, rows, "people", {
        "MRN": "source_ids", "Pt_Name": "split:first_name,last_name", "DOB": "birth_date", "Sex": "ignore",
        "Phone": "phone", "Email": "email", "Plan": "plan_type", "Portal_Consent": "marketing_opt_in",
        "Registered": "created_at"}, "MRN")
    ds.tricky += [(F, "Pt_Name")]

    # --- Clinic B (people, with free-text notes) ------------------------------
    F2 = "clinic_b_patients.csv"
    notes_pool = ["Prefers morning appointments.", "Requested Spanish-speaking provider.", "Uses patient portal.",
                  "Parking validation requested.", "Moved from Westside clinic."]
    clinical = ["Diagnosed with type 2 diabetes, on metformin 500 mg.", "Allergic to penicillin.",
                "Prescribed lisinopril 10 mg for hypertension.", "Reports anxiety symptoms; referred out."]
    rows, pno_of = [], {}
    for i, p in enumerate(in_b):
        rid = f"B-{20000 + i}"
        pno_of[p["true_id"]] = rid
        first = NICK.get(p["first"], p["first"]) if rng.random() < 0.3 else p["first"]
        note = rng.choice(notes_pool)
        if rng.random() < 0.12:
            note = f"{rng.choice(clinical)} {note}"
            ds.plant("sensitive_in_notes", F2, rid)
        email = p["email"]
        if rng.random() < 0.04:
            email = email.replace("@", " at ")
            ds.plant("email_invalid", F2, rid)
        rows.append({"PatientNo": rid, "FirstName": first, "LastName": p["last"],
                     "BirthDate": p["dob"].strftime("%Y-%m-%d"), "MobilePhone": ds.messy_phone(p["phone"]),
                     "EmailAddr": email, "PlanType": p["plan"], "Notes": note,
                     "CreatedOn": ds.dt_between(datetime(2018, 1, 1, tzinfo=timezone.utc), TODAY).strftime("%m/%d/%Y %H:%M")})
        ds.plant("phone_format", F2, rid)
        ds.plant("date_format", F2, rid)
        ds.lineage_row(F2, rid, p["true_id"])
    ds.save(F2, rows, "people", {
        "PatientNo": "source_ids", "FirstName": "first_name", "LastName": "last_name", "BirthDate": "birth_date",
        "MobilePhone": "phone", "EmailAddr": "email", "PlanType": "plan_type", "Notes": "ignore",
        "CreatedOn": "created_at"}, "PatientNo")
    ds.tricky += [(F2, "Notes")]

    # --- Appointments (events, linked by patient_ref -> MRN or PatientNo) ------
    F3 = "appointments.csv"
    rows, aid = [], 900000
    types = ["Annual Physical", "Follow-up", "Lab Work", "Telehealth Visit", "Vaccination"]
    for _ in range(1500):
        p = rng.choice(everyone)
        ref = mrn_of.get(p["true_id"]) or pno_of.get(p["true_id"])
        if p["true_id"] in mrn_of and p["true_id"] in pno_of and rng.random() < 0.5:
            ref = pno_of[p["true_id"]]
        aid += 1
        rid = f"APT{aid}"
        when = ds.dt_between(datetime(2025, 1, 1, tzinfo=timezone.utc), TODAY - timedelta(hours=1))
        if rng.random() < 0.006:
            when = TODAY + timedelta(days=rng.randint(30, 300))
            ds.plant("timestamp_future", F3, rid)
        copay = rng.choice(["$0.00", "$25.00", "$40.00", "$15.00"])
        rows.append({"appt_id": rid, "patient_ref": ref, "appt_type": rng.choice(types),
                     "scheduled_for": when.strftime("%b %d, %Y %I:%M %p"), "visit_status": "Completed",
                     "copay": copay})
        ds.plant("date_format", F3, rid)
        ds.lineage_row(F3, rid, p["true_id"])
    for _ in range(20):  # appointments for records not in either export
        aid += 1
        rows.append({"appt_id": f"APT{aid}", "patient_ref": f"A{rng.randint(300000, 399999)}", "appt_type": "Lab Work",
                     "scheduled_for": ds.dt_between(datetime(2026, 1, 1, tzinfo=timezone.utc), TODAY).strftime("%b %d, %Y %I:%M %p"),
                     "visit_status": "Completed", "copay": "$0.00"})
        ds.lineage_row(F3, f"APT{aid}", "")
    ds.save(F3, rows, "events", {
        "appt_id": "event_id", "patient_ref": "person_ref", "appt_type": "event_type",
        "scheduled_for": "event_timestamp", "visit_status": "ignore", "copay": "copay_amount"}, "appt_id")
    ds.tricky += [(F3, "patient_ref")]

    # A copay is what a patient pays at a visit, not a purchase, so it isn't revenue: it gets its own field
    ds.write([{"name": "plan_type", "table": "profiles", "type": "text", "description": "Insurance plan"},
              {"name": "copay_amount", "table": "events", "type": "number", "description": "Patient copay for the visit"}])
    print(f"  patients at both clinics: {len(set(mrn_of) & set(pno_of))}; parent/junior pairs (must stay separate): {len(juniors)}")


if __name__ == "__main__":
    edtech()
    adtech()
    health()
