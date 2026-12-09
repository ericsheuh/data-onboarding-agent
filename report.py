"""
Readiness report (Claude) - runs LAST, after quality checks AND duplicate matching.

Python already found and counted every problem (checks.py) and resolved identities
(match.py). Claude's job is the part that needs judgment and plain language: rank what
matters for go-live, explain why in business terms, and say who needs to do what.

Why it runs last: the first real API run placed this step before matching, and the report
recommended "merge duplicates on email", which would have merged the household pairs
(different people sharing an email). Given the actual matching results, it reports what
happened instead of guessing at what should.

Usage:
    python report.py             # calls Claude, writes staged/quality_report.md
    python report.py --offline   # re-uses the saved response
"""

import argparse
import os
from pathlib import Path

import pandas as pd

import schema

try:  # read the API key from a .env file if present
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

import paths

ROOT = Path(__file__).parent
STAGED = paths.out("staged")
MATCHED = paths.out("matched")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 16000  # room for Claude to think AND write the answer

def reply_text(msg):
    """Return Claude's written answer, skipping any 'thinking' blocks."""
    texts = [b.text for b in msg.content if b.type == "text"]
    if not texts:
        raise RuntimeError(f"Claude returned no written answer (stop_reason={msg.stop_reason}). "
                           "If stop_reason is max_tokens, raise MAX_TOKENS at the top of this file.")
    return "".join(texts)


SYSTEM = """You are an implementation lead at a customer data platform, writing the data
readiness report for a new customer's onboarding. Your readers are the customer's data
contact and your own onboarding team. Be specific, plain-spoken and practical. Rank by
impact on go-live, not by row count. Never invent numbers: use only the figures given.
Only recommend actions that are consistent with the results provided; if a step has
already been done, report its outcome rather than recommending it."""


def matching_facts() -> str:
    """Plain-text summary of what duplicate matching and event linking actually did."""
    staged = pd.read_csv(STAGED / "profiles_staged.csv", dtype=str, keep_default_na=False)
    name = dict(zip(staged.source_ids, staged.first_name + " " + staged.last_name))
    pairs = pd.read_csv(MATCHED / "pair_decisions.csv")
    profiles = pd.read_csv(MATCHED / "profiles.csv")
    events = pd.read_csv(MATCHED / "events.csv", keep_default_na=False)

    counts = pairs.decision.value_counts()
    households = pairs[(pairs.decision == "separate") & (pairs.same_email)]
    review = pairs[pairs.decision == "review"]
    methods = events.link_method.value_counts()
    recovered = int(events.link_method.str.contains("recovered").sum())

    lines = [
        f"Candidate duplicate pairs examined: {len(pairs)}",
        f"  merged: {counts.get('merge', 0)}, kept separate: {counts.get('separate', 0)}, "
        f"awaiting human review (NOT merged yet): {counts.get('review', 0)}",
        f"  Of the pairs kept separate, {len(households)} share an email but are different people "
        f"(e.g. shared household or guardian emails). Email alone must not be used to merge.",
    ]
    for r in review.itertuples():
        lines.append(f"  Review pending: {name[r.record_a]} / {name[r.record_b]} - {r.decided_by}")
    lines += [
        f"Person records {len(staged)} -> unified profiles {len(profiles)} "
        f"({counts.get('review', 0)} pairs still split until a person approves them)",
        f"Profiles with alternate emails kept (from merged records or events): "
        f"{int((profiles.alternate_emails.fillna('').astype(str) != '').sum()) if 'alternate_emails' in profiles else 0}; "
        f"primary email = the address used most in the person's activity",
        f"Profiles flagged for consent review (unknown or conflicting opt-in): "
        f"{int(profiles.needs_consent_review.sum())}",
        f"Events: {len(events):,} staged. Linked by email: {methods.get('email', 0):,}; "
        f"by an ID pointing to a person record: {methods.get('id reference', 0):,}; "
        f"by hashed email: {methods.get('hashed email', 0):,}; "
        f"recovered via phone match (person had no usable email): {recovered:,}; "
        f"by phone (event had only a phone number): {methods.get('phone', 0):,}; "
        f"via shared email + name: {methods.get('email + name', 0)}",
        f"Still unlinked: {methods.get('unmatched', 0)} unmatched (no usable identifier, or an unknown "
        f"person) + {methods.get('ambiguous', 0)} ambiguous (shared email with no name; cannot tell which person)",
    ]
    return "\n".join(lines)


def files_line() -> str:
    parts = []
    for src in paths.sources():
        n = len(pd.read_csv(paths.files_dir() / src["file"], dtype=str))
        parts.append(f"{src['file']} ({src['role']}, {n:,} rows)")
    return ", ".join(parts)


def build_prompt() -> str:
    summary = pd.read_csv(STAGED / "issue_summary.csv")
    profiles = pd.read_csv(STAGED / "profiles_staged.csv")
    held = pd.read_csv(STAGED / "events_held_back.csv")
    summary = summary[summary.check != "event_unmatched"]  # superseded by the matching results below
    return f"""CONTEXT
Files received: {files_line()}.
Pipeline completed: field mapping -> value standardizing -> duplicate matching -> event linking.
{len(profiles)} CRM records were standardized. Events = web rows + support tickets (each ticket is one
support_ticket event); {len(held)} web events were held back for review, the rest were staged.
Automatic fixes were applied where the rule is unambiguous (formats, codes, casing).
All source times were assumed to be UTC.
Client: {schema.active_client()}. Custom fields added for this client: {", ".join(f"{f['name']} ({f['table']}, {f['type']})" for f in schema.CUSTOM_FIELDS if not f.get("shared")) or "none"}.

DATA QUALITY ISSUES (one row per check; rows = affected records)
{summary.to_csv(index=False)}
MATCHING AND LINKING RESULTS (already done)
{matching_facts()}

WRITE A REPORT IN MARKDOWN WITH THESE SECTIONS
1. Bottom line: 2-3 sentences. Can we go live, and what is blocking it?
2. Needs the customer's action: ranked list. For each: the problem, rows affected, why it
   matters in business terms, and the exact ask.
3. Needs our team's decision: things we can resolve internally, with a recommendation.
   Include any duplicate pairs awaiting review.
4. What the pipeline resolved: one short table (item, count, what was done), covering
   automatic fixes and matching outcomes. No commentary.
5. Assumptions to confirm: anything we assumed that the customer should confirm.
Keep it under 500 words."""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    prompt = build_prompt()
    (STAGED / "report.prompt.txt").write_text(SYSTEM + "\n\n" + prompt)
    out = STAGED / "quality_report.md"
    if args.offline:
        if not out.exists():
            out.write_text("# Readiness report\n\nNo saved report yet for this client. Run the pipeline "
                           "once in Live mode to have Claude write it.")
        print(out.read_text())
        return
    import anthropic
    msg = anthropic.Anthropic().messages.create(
        model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, messages=[{"role": "user", "content": prompt}])
    text = reply_text(msg)
    paths.save_ai_answer("staged", out.name, text)
    print(text)


if __name__ == "__main__":
    main()
