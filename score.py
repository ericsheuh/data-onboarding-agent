"""
Scorecard: grade the active client's results against its sample dataset's answer key.

Works for any sample dataset whose truth/ folder has:
  mapping_key.csv     source_file, source_column, target_field   (the right mapping)
  tricky_columns.csv  source_file, source_column                 (where a person should be asked)
  planted_checks.csv  check, source_file, source_id              (every planted data problem)
  record_lineage.csv  source_file, source_id, true_profile_id    (which real person each row is)

Uploaded data has no answer key, so there's nothing to score: the review queue and the
readiness score are how a real customer's data is judged.

How edits in the app affect the score (graded per source column, so the total never changes):
  - A left-out column turned into a custom field (e.g. Loyalty Tier -> loyalty_tier) counts as correct.
  - A column that belongs in a core field, moved to a custom field instead (e.g. the real email column
    -> contact_email), counts as a miss: matching and linking depend on the core field.
  - Adding a custom field doesn't add a column to the score; it only changes where a column goes.
  - Renaming a field has no effect: renames only change names in exported files.
  - Hiding a core field can cause a miss: the column that belongs there gets left out instead.

Usage:
    python score.py
"""

import json
import sys

import pandas as pd

import paths
from schema import CORE_NAMES, CUSTOM_FIELDS

truth = paths.truth_dir()
if truth is None:
    print("No answer key for this client (uploaded data). Use the review queue and readiness score instead.")
    sys.exit(0)

mapping = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv", keep_default_na=False)
key = pd.read_csv(truth / "mapping_key.csv", keep_default_na=False)
custom_names = {f["name"] for f in CUSTOM_FIELDS}

# ---------------------------------------------------------------------------
# Field mapping
# ---------------------------------------------------------------------------
m = key.merge(mapping, on=["source_file", "source_column"], how="left", suffixes=("_expected", "_agent"))
# A custom field counts as correct only where the answer key doesn't expect a core field
# (e.g. Loyalty Tier or a copay); a real email column mapped to a custom field is still a miss.
m["customized"] = m["target_field_agent"].isin(custom_names) & (
    (m["target_field_expected"] == "ignore") | ~m["target_field_expected"].isin(CORE_NAMES))
m["correct"] = (m["target_field_expected"] == m["target_field_agent"]) | m["customized"]
right, total = int(m["correct"].sum()), len(m)
print(f"MAPPING ACCURACY: {right} of {total} columns correct ({right / total:.0%})")
if m["customized"].any():
    print("  Mapped to this client's custom fields: " + ", ".join(m.loc[m.customized, "source_column"]))
for _, r in m[~m["correct"]].iterrows():
    print(f"  Miss: {r.source_file} :: {r.source_column}: expected {r.target_field_expected}, "
          f"agent said {r.target_field_agent} ({r.confidence})")

was_flagged = (m["flagged_for_review"].astype(str) == "True") if "flagged_for_review" in m else m["status"] == "needs_review"
flagged = {(r.source_file, r.source_column) for r, f in zip(m.itertuples(), was_flagged) if f}
tricky_file = truth / "tricky_columns.csv"
if tricky_file.exists():
    tricky = {tuple(x) for x in pd.read_csv(tricky_file)[["source_file", "source_column"]].values}
    print(f"REVIEW ROUTING: {len(tricky & flagged)} of {len(tricky)} tricky columns sent to human review")
    for f, c in sorted(tricky - flagged):
        print(f"  Not flagged: {f} :: {c}")
confident_wrong = int(((~m["correct"]) & (m["confidence"] == "high")).sum())
acc = {"mapping_right": right, "mapping_total": total, "confident_wrong": confident_wrong}
if tricky_file.exists():
    acc.update(tricky_flagged=len(tricky & flagged), tricky_total=len(tricky))
print(f"CONFIDENT MISTAKES (wrong AND high confidence): {confident_wrong}\n")

# ---------------------------------------------------------------------------
# Planted data problems
# ---------------------------------------------------------------------------
planted_file = truth / "planted_checks.csv"
if planted_file.exists():
    planted = pd.read_csv(planted_file, dtype=str)
    found = pd.read_csv(paths.out("staged") / "issues.csv", dtype=str)
    rows = []
    for check, g in planted.groupby("check"):
        want = set(zip(g.source_file, g.source_id))
        got = set(zip(found[found.check == check].source_file, found[found.check == check].source_id))
        rows.append({"check": check, "planted": len(want), "caught": len(want & got),
                     "recall": f"{len(want & got) / len(want):.0%}", "extra": len(got - want)})
    sc = pd.DataFrame(rows)
    acc.update(issue_types_caught=int((sc.caught > 0).sum()), issue_types_total=len(sc))
    print(f"ISSUES DETECTED: {(sc.caught > 0).sum()} of {len(sc)} planted problem types")
    print(sc.to_string(index=False) + "\n")

# ---------------------------------------------------------------------------
# People and event linking
# ---------------------------------------------------------------------------
lineage = pd.read_csv(truth / "record_lineage.csv", dtype=str, keep_default_na=False)
truth_of = dict(zip(lineage.source_id, lineage.true_profile_id))
people_files = {s["file"] for s in paths.sources() if s["role"] == "people"}
profiles = pd.read_csv(paths.out("matched") / "profiles.csv", dtype=str, keep_default_na=False)
events = pd.read_csv(paths.out("matched") / "events.csv", dtype=str, keep_default_na=False)

profile_truth, false_merges = {}, 0
for p in profiles.itertuples():
    people = {truth_of.get(s, "?") for s in p.source_ids.split("|")}
    false_merges += len(people) > 1
    profile_truth[p.profile_id] = people.pop() if len(people) == 1 else "MIXED"
real = set(lineage[lineage.source_file.isin(people_files)].true_profile_id) - {""}
counts = pd.Series([t for t in profile_truth.values() if t != "MIXED"]).value_counts()
exact = int((counts == 1).sum())
missed = int((counts > 1).sum())
print("PROFILES")
print(f"  {len(real)} real people -> {len(profiles)} unified profiles")
print(f"  Exactly right (one person = one profile): {exact} of {len(real)}")
print(f"  False merges (two people joined): {false_merges}   <- the dangerous error")
print(f"  Missed merges (one person split): {missed}")

events["true_person"] = events.event_id.map(truth_of).fillna("")
events["linked_person"] = events.profile_id.map(profile_truth).fillna("")
has_person = events.true_person != ""
linked = events.profile_id != ""
right_ev = int((has_person & linked & (events.true_person == events.linked_person)).sum())
print("\nEVENTS")
print(f"  Linked to the right person: {right_ev:,} of {int(has_person.sum()):,} "
      f"({right_ev / max(int(has_person.sum()), 1):.1%})")
print(f"  Linked to the WRONG person: {int((linked & (events.true_person != events.linked_person)).sum())}")
print(f"  Left unlinked (person exists but couldn't be matched): {int((has_person & ~linked).sum())}")
print(f"  Orphans correctly left unlinked: {int((~has_person & ~linked).sum())} of {int((~has_person).sum())}")
print("  By link method: " + ", ".join(f"{k}: {v}" for k, v in events.link_method.value_counts().items()))

acc.update(real_people=len(real), profiles=len(profiles), exact_profiles=exact, false_merges=int(false_merges),
           missed_merges=missed, events_with_person=int(has_person.sum()), events_right=right_ev,
           events_wrong=int((linked & (events.true_person != events.linked_person)).sum()))
(paths.out("staged") / "accuracy.json").write_text(json.dumps(acc))
