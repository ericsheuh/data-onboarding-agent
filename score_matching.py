"""
Phase 4 - Score duplicate matching and event linking against the truth.

Profiles: did each true person end up as exactly one unified profile?
  - false merge  = one unified profile contains two different real people (the dangerous error)
  - missed merge = one real person split across two unified profiles
Events: did each event land on the right person?
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
lineage = pd.read_csv(ROOT / "data" / "truth" / "record_lineage.csv", dtype=str, keep_default_na=False)
planted = pd.read_csv(ROOT / "data" / "truth" / "planted_rows.csv", dtype=str)
profiles = pd.read_csv(ROOT / "matched" / "profiles.csv", dtype=str, keep_default_na=False)
events = pd.read_csv(ROOT / "matched" / "events.csv", dtype=str, keep_default_na=False)
truth_of = dict(zip(lineage.source_id, lineage.true_profile_id))

# --- Profiles -------------------------------------------------------------
profile_truth = {}
false_merges = 0
for p in profiles.itertuples():
    people = {truth_of[s] for s in p.source_ids.split("|")}
    if len(people) > 1:
        false_merges += 1
    profile_truth[p.profile_id] = people.pop() if len(people) == 1 else "MIXED"

true_people = set(lineage[lineage.source_file == "crm_contacts.csv"].true_profile_id)
splits = pd.Series(list(profile_truth.values())).value_counts()
missed_merges = int((splits[splits.index != "MIXED"] > 1).sum())
exact = sum(1 for t in profile_truth.values() if t != "MIXED" and splits[t] == 1)

dup_ids = set(planted[planted.issue_id == "17"].source_id)
house_ids = set(planted[planted.issue_id == "19"].source_id)
in_profile = {s: p.profile_id for p in profiles.itertuples() for s in p.source_ids.split("|")}
dup_people = {truth_of[s] for s in dup_ids}
dups_merged = sum(1 for person in dup_people
                  if len({in_profile[s] for s, t in truth_of.items() if t == person and s in in_profile}) == 1)
house_kept_apart = len({in_profile[s] for s in house_ids}) == len(house_ids)

print("PROFILES")
print(f"  {len(true_people)} real people  ->  {len(profiles)} unified profiles")
print(f"  Exactly right (one person = one profile): {exact} of {len(true_people)}")
print(f"  False merges (two people joined): {false_merges}   <- the dangerous error")
print(f"  Missed merges (one person split):  {missed_merges}")
print(f"  Issue 17 nickname duplicates merged: {dups_merged} of {len(dup_people)}")
print(f"  Issue 19 household pairs kept separate: {'all 5' if house_kept_apart else 'NO - false merge'}")

# --- Events ---------------------------------------------------------------
events["true_person"] = events.event_id.map(truth_of)
events["linked_person"] = events.profile_id.map(profile_truth).fillna("")
has_person = events.true_person != ""
linked = events.profile_id != ""

right = (has_person & linked & (events.true_person == events.linked_person)).sum()
wrong = (linked & (events.true_person != events.linked_person)).sum()
missed = (has_person & ~linked).sum()
orphans_ok = (~has_person & ~linked).sum()

print("\nEVENTS")
print(f"  Linked to the right person: {right:,} of {has_person.sum():,} ({right / has_person.sum():.1%})")
print(f"  Linked to the WRONG person: {wrong}")
print(f"  Left unlinked (person exists but couldn't be matched): {missed}")
print(f"  True orphans correctly left unlinked: {orphans_ok} of {(~has_person).sum()}")
rec = events[events.link_method.str.contains("recovered")]
rec_right = (rec.true_person == rec.linked_person).sum()
print(f"  Recovered via support-ticket phone: {len(rec)} events ({rec_right} correct)")
print("\n  Unlinked events by reason:")
print(events[~linked].groupby("link_method").size().to_string())
