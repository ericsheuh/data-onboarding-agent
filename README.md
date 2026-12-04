# Data Onboarding Agent

**Turns a new customer's messy data exports into clean, matched, load-ready data, and tells you exactly what still needs a human.**

Built with Python and Claude as a portfolio project. All customer data is synthetic.

🔗 **Live demo:** [data-on-boarding-agent.streamlit.app](https://data-on-boarding-agent.streamlit.app/) (opens in Saved mode, which replays the AI's last real answers for free)

---

## The problem

When a company onboards onto a data platform (a CDP, a CRM, an ad platform), their data arrives from systems that label and format everything differently. Problems usually surface weeks into implementation: missing emails, unknown consent, duplicate people. That delays go-live and erodes the customer's trust.

This agent finds those problems on **day one**, fixes what has one right answer, and routes the judgment calls to a person.

## What it does

```mermaid
flowchart LR
    A[Messy exports<br/>CRM · web events · helpdesk] --> B[Map columns<br/>Claude + guardrail]
    B --> C[Clean values<br/>Python rules]
    C --> D[Match duplicates<br/>and link events<br/>rules + Claude]
    D --> E[Readiness report<br/>Claude, grounded in results]
    B -. uncertain .-> R[Human review queue]
    D -. uncertain .-> R
    R --> B
```

1. **Map columns:** Claude maps each source column (`Email_Address`, `Field_7`, `requester`, ...) to the target schema, with a confidence level and a plain-language reason.
2. **Clean values:** Python standardizes dates, phones, states, ZIPs, status codes, consent flags and revenue, and flags invalid data: typo'd emails, future timestamps, negative purchases, personal data in free-text notes.
3. **Match duplicates and link events:** rules handle the clear cases; Claude decides the uncertain ones. Customers missing an email in the CRM are recovered through their support-ticket phone numbers.
4. **Report and score:** a readiness score (0-100) with a visible breakdown, plus a report that separates what the customer must fix from what the team decides.

## Results (real API run)

| Measure | Result |
| --- | --- |
| Column mapping accuracy | 26 of 26 |
| Tricky columns sent to human review | 3 of 3 |
| Confident mistakes (wrong *and* marked high confidence) | 0 |
| Planted data-quality issues detected | 13 of 13 |
| Real people resolved to exactly one profile | 500 of 500 (after review) |
| False merges (two different people joined) | 0 |
| Events linked to the right person | 92.1%, none to the wrong person |
| Events recovered via support-ticket phone match | 387 |
| Readiness score | 90 → 95 after human review |

Scores come from a hidden answer key: the synthetic data was generated with 20 planted problems, so results can be measured instead of eyeballed.

## Design decisions

- **The model's confidence isn't the only safety check.** On the first real run, Claude mapped two competing date columns correctly but marked both "high confidence," so neither went to review. A rule-based guardrail now forces review whenever two columns compete for the same field.
- **AI summaries are grounded in actual results.** The first report ran before duplicate matching and recommended "merge on email," which would have merged households sharing one address. The report now runs last and is given what matching actually did.
- **A false merge is worse than a missed one.** Only high-confidence merges happen automatically. Run-to-run, the model's confidence varied on the same pairs, so medium-confidence merges always wait for a person.
- **Nothing is guessed.** Blank consent stays unknown, typo'd emails are flagged rather than auto-corrected, invalid events are held back rather than loaded.
- **Nothing is silently dropped.** When merged records disagree, the primary email is the one the person actually uses; the others are kept as `alternate_emails`, and a merge log records every choice.
- **Core schema, custom fields.** Every client shares a fixed core schema (matching and consent depend on it), and each client can add custom fields, like a ticket category or device type. Columns containing personal data can't be added.

## The app

- **Review queue:** each judgment call is a yes/no question with sample values, why it was flagged, and Claude's reasoning. Duplicates get a side-by-side ✓/✗ comparison. Every decision can be undone.
- **Target schema:** per-client custom fields, added from left-out columns in one click.
- **Before / after:** the customer's file next to the cleaned output, row for row and column for column, with changed values highlighted.
- **Readiness report** and a **scorecard** against the answer key.

## Run it locally

```bash
bash setup.sh          # one-time: creates a virtual environment and installs dependencies
# add your Anthropic API key to .env (copied from .env.example)
bash run_app.sh        # opens the app at http://localhost:8501
```

Without an API key, the app runs in **Saved** mode, replaying the AI's last real answers. `bash run_all.sh` runs the whole pipeline in the terminal with scores.

## Project structure

| File | Role |
| --- | --- |
| `generate_data.py` | Synthetic messy exports, clean truth and answer keys |
| `schema.py` | Core target schema plus per-client custom fields |
| `mapper.py` | Column profiling, Claude mapping, competing-column guardrail |
| `checks.py` | Value standardizing and quality checks (no AI) |
| `match.py` | Duplicate matching, survivorship, merge log, event linking |
| `report.py` | Readiness report, grounded in the pipeline's results |
| `readiness.py` | Readiness score and breakdown |
| `review_store.py` | Human review decisions, applied on every run |
| `app.py` | Streamlit app |
| `score_*.py` | Scoring against the answer key |
| `docs/BUILD_LOG.md` | Phase-by-phase notes, including what changed after each real run and why |
