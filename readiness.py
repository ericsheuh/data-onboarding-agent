"""
Readiness score: one number out of 100 that says how ready this customer's data is to go live,
with a transparent breakdown so nobody has to take the number on faith.

Five components, each scored as (share of the good thing) x (its weight):

  Mapping confirmed     15  columns not waiting for human review
  Contactable profiles  25  unified profiles with a usable email (needed to match and to message)
  Consent known         15  profiles whose marketing opt-in is known and unconflicted
  Valid events          15  events that passed validity checks (not held back)
  Identity resolved     30  events linked to a person (25) + duplicate pairs decided (5)

Weights reflect go-live impact: identity and contactability drive whether the platform is
useful at all; consent decides whether you can message people; mapping is usually quick to fix.

Usage:
    python readiness.py
"""

import pandas as pd

import paths


def _n(count: int, word: str) -> str:
    """'1 column', '11 columns'."""
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def compute(root=None) -> dict:
    mapping = pd.read_csv(paths.out("mappings") / "proposed_mapping.csv")
    profiles = pd.read_csv(paths.out("matched") / "profiles.csv", keep_default_na=False)
    events = pd.read_csv(paths.out("matched") / "events.csv", keep_default_na=False)
    held = pd.read_csv(paths.out("staged") / "events_held_back.csv")
    pairs = pd.read_csv(paths.out("matched") / "pair_decisions.csv")

    pending_cols = int((mapping.status == "needs_review").sum())
    with_email = int((profiles.email != "").sum())
    consent_ok = int((profiles.needs_consent_review.astype(str) != "True").sum())
    linked = int((events.profile_id != "").sum())
    pending_pairs = int((pairs.decision == "review").sum())

    parts = [
        ("Mapping confirmed", 15, len(mapping) - pending_cols, len(mapping),
         f"{_n(pending_cols, 'column')} waiting for review"),
        ("Contactable profiles", 25, with_email, len(profiles),
         f"{_n(len(profiles) - with_email, 'profile')} with no usable email"),
        ("Consent known", 15, consent_ok, len(profiles),
         f"{_n(len(profiles) - consent_ok, 'profile')} with unknown or conflicting opt-in"),
        ("Valid events", 15, len(events), len(events) + len(held),
         f"{_n(len(held), 'event')} held back (future dates, negative amounts)"),
        ("Events linked to a person", 25, linked, len(events),
         f"{_n(len(events) - linked, 'event')} not linked to anyone"),
        ("Duplicate pairs decided", 5, len(pairs) - pending_pairs, max(len(pairs), 1),
         f"{_n(pending_pairs, 'pair')} waiting for review"),
    ]
    rows = []
    for name, weight, good, total, gap in parts:
        share = good / total if total else 1.0
        rows.append({"component": name, "weight": weight, "good": good, "total": total,
                     "share": share, "points": round(weight * share, 1), "gap": gap})
    score = round(sum(r["points"] for r in rows))
    pending = pending_cols + pending_pairs
    # A high score can't be "Ready" while decisions are still waiting on a person
    if pending:  # decisions waiting on a person always mean "not ready", however high the score
        label = "Not ready: review decisions still open"
    elif score >= 90:
        label = "Ready"
    elif score >= 75:
        label = "Nearly ready"
    else:
        label = "Not ready"
    return {"score": score, "components": rows, "label": label, "pending_reviews": pending}


if __name__ == "__main__":
    r = compute()
    print(f"READINESS SCORE: {r['score']}/100 ({r['label']})\n")
    for c in r["components"]:
        print(f"  {c['component']:28s} {c['points']:>5}/{c['weight']:<3}  {c['share']:.0%}  - {c['gap']}")
