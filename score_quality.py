"""
Phase 3 - Score the quality checks against the planted issues.

For each planted issue Phase 3 is responsible for, report:
  - recall: share of the planted rows that a check flagged
  - extra flags: rows flagged that weren't planted (not always wrong - see notes)
Mapping (1-4) was scored in Phase 2; duplicates (17-19) are Phase 4.

The CHECK_TO_ISSUE table exists only for scoring. checks.py never sees issue numbers,
so it can't "cheat" by looking at the answer key.
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
issues = pd.read_csv(ROOT / "staged" / "issues.csv")
planted = pd.read_csv(ROOT / "data" / "truth" / "planted_rows.csv")
key = pd.read_csv(ROOT / "data" / "truth" / "answer_key.csv")

CHECK_TO_ISSUE = {
    "date_format": 5, "state_format": 6, "phone_format": 7, "revenue_text": 8, "status_code": 9,
    "opt_in_code": 10, "opt_in_blank": 10, "zip_leading_zero": 11, "email_missing": 12,
    "event_unmatched": 13, "email_invalid": 14, "timestamp_future": 15, "revenue_negative": 16,
    "sensitive_in_notes": 20,
}
issues["issue_id"] = issues["check"].map(CHECK_TO_ISSUE)

rows = []
for issue_id in sorted(set(CHECK_TO_ISSUE.values())):
    want = planted[planted.issue_id == issue_id]
    want = set(zip(want.source_file, want.source_id))
    got = issues[issues.issue_id == issue_id]
    got = set(zip(got.source_file, got.source_id))
    rows.append({
        "issue_id": issue_id,
        "issue": key.loc[key.issue_id == issue_id, "issue"].iloc[0],
        "planted_rows": len(want),
        "flagged": len(got),
        "caught": len(want & got),
        "recall": f"{len(want & got) / len(want):.0%}" if want else "n/a",
        "extra_flags": len(got - want),
    })
score = pd.DataFrame(rows)
caught = (score["caught"] > 0).sum()
print(f"ISSUES DETECTED: {caught} of {len(score)} planted issues in Phase 3's scope\n")
print(score[["issue_id", "planted_rows", "caught", "recall", "extra_flags", "issue"]].to_string(index=False))
score.to_csv(ROOT / "staged" / "quality_scorecard.csv", index=False)
