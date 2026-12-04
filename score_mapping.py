"""
Phase 2 - Score the agent's field mappings against the answer key.

Reports:
  - Mapping accuracy: how many columns went to the right target field
  - Review routing: were the genuinely tricky columns sent to a human?
Usage:
    python score_mapping.py
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
proposed = pd.read_csv(ROOT / "mappings" / "proposed_mapping.csv")
key = pd.read_csv(ROOT / "data" / "truth" / "mapping_key.csv")

# Columns a careful human would hesitate on (planted issues 3 and 4, plus judgment calls)
TRICKY = {("crm_contacts.csv", "Field_7"), ("crm_contacts.csv", "Created"), ("crm_contacts.csv", "Last_Modified")}

merged = key.merge(proposed, on=["source_file", "source_column"], how="left",
                   suffixes=("_expected", "_agent"))
merged["correct"] = merged["target_field_expected"] == merged["target_field_agent"]
# A column a person deliberately mapped to one of this client's custom fields is intended, not an error
from schema import CUSTOM_FIELDS
custom_names = {f["name"] for f in CUSTOM_FIELDS}
merged["customized"] = merged["target_field_agent"].isin(custom_names)
merged["correct"] |= merged["customized"]

total, right = len(merged), int(merged["correct"].sum())
print(f"MAPPING ACCURACY: {right} of {total} columns correct ({right / total:.0%})")
if merged["customized"].any():
    print("  Mapped to this client's custom fields: " + ", ".join(merged.loc[merged.customized, "source_column"]))
print()
for f, g in merged.groupby("source_file", sort=False):
    print(f"  {f:22s} {int(g['correct'].sum())}/{len(g)}")

wrong = merged[~merged["correct"]]
if len(wrong):
    print("\nMisses:")
    for _, r in wrong.iterrows():
        print(f"  {r.source_file} :: {r.source_column}: expected {r.target_field_expected}, "
              f"agent said {r.target_field_agent} ({r.confidence})")

was_flagged = merged["flagged_for_review"] if "flagged_for_review" in merged else merged["status"] == "needs_review"
flagged = {(r.source_file, r.source_column) for r, f in zip(merged.itertuples(), was_flagged) if f}
caught = TRICKY & flagged
print(f"\nREVIEW ROUTING: {len(caught)} of {len(TRICKY)} tricky columns sent to human review")
missed = TRICKY - flagged
for f, c in sorted(missed):
    print(f"  Not flagged: {f} :: {c}")
extra = flagged - TRICKY
print(f"  Also flagged (not planted as tricky): {len(extra)} -> "
      + ", ".join(c for _, c in sorted(extra)))

wrong_high = merged[(~merged["correct"]) & (merged["confidence"] == "high")]
print(f"\nCONFIDENT MISTAKES (wrong AND high confidence): {len(wrong_high)}"
      "  <- the dangerous kind: these would load without review")

merged.to_csv(ROOT / "mappings" / "mapping_scorecard.csv", index=False)
