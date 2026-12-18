# Data Onboarding Agent

**Turns a new client's messy data exports into clean, standardized, load-ready data, and flags only the decisions that need your review.**

Built with Python and Claude as a portfolio project. All customer data is synthetic.

**Live demo:** [data-on-boarding-agent.streamlit.app](https://data-on-boarding-agent.streamlit.app/) (no sign-up; runs on synthetic data)

**Built by:** Eric Shia. See my other projects at [ericshia.com](https://ericshia.com).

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

Everything is driven by the mapping, not by file names, so the same pipeline works for any client's files. Events link to people by email, by an ID that points to a person (like a student ID or MRN), by a hashed email, or by phone.

1. **Map columns:** Claude maps each source column (`Email_Address`, `Field_7`, `requester`, ...) to the target schema, with a confidence level and a plain-language reason.
2. **Clean values:** Python standardizes dates, phones, states, ZIPs, status codes, consent flags and revenue, and flags invalid data: typo'd emails, future timestamps, negative purchases, personal data in free-text notes.
3. **Match duplicates and link events:** rules handle the clear cases; Claude decides the uncertain ones. Customers missing an email in the CRM are recovered through their support-ticket phone numbers.
4. **Report and score:** a readiness score (0-100) with a visible breakdown, plus a report that separates what the customer must fix from what the team decides.

## Sample datasets: four industries, one engine

| Dataset | Files | What makes it hard |
| --- | --- | --- |
| **Retail / CDP** | CRM contacts, website events, helpdesk tickets | Shared household emails, customers missing emails recovered through ticket phone numbers |
| **Ed tech** | SIS students, LMS accounts, LMS activity | Twins who share a guardian's phone and birth date, "Last, First" names, activity linked by student ID |
| **Ad tech** | CRM audience, online conversions, in-store sales | Conversions keyed by **hashed** emails (some hashed without normalizing first), sales keyed only by phone |
| **Health tech** | Clinic A patients, Clinic B patients, appointments | Patients seen at both clinics, parents and juniors with the same name, two-digit birth years, diagnoses in free-text notes |

Each sample has planted problems and a hidden answer key, so the Scorecard measures the agent instead of eyeballing it. You can also **upload your own CSVs** for a new client and tell the app which files hold people and which hold events. New files need a Claude Live run: locally that uses your own API key; on the public demo it's passcode-protected (contact me for the passcode). Use synthetic data only on the public demo.

## Results: retail sample (real API run)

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

## The app: four steps

1. **Add Data:** pick one of the four demo clients, or create a new client and add its files: upload CSVs from your computer, or choose CSV files, Google Sheets or Excel files from Google Drive (when Drive is set up; see below).
2. **Target Schema, then run the agent:** choose an industry template (General, Retail, Ad Tech, Ed Tech, Health Tech; the app recommends one from the file and column names), adjust fields if needed (rename, describe, hide, or add custom fields), then click **Run agent**. Each stage ticks off as it runs. Choose **Demo Replay** (free, replays Claude's saved answers) or **Claude Live**.
3. **Review:** one compact row per judgment call. Yes accepts Claude's suggestion, No lets you pick a different field or create one, and Details shows sample values, why it was flagged and Claude's reasoning. Duplicates get the same treatment with a side-by-side comparison. Every decision can be undone, and decisions are reused on every run.
4. **Results:** three tabs.
   - **Readiness report:** the score with its breakdown, plus the report Claude writes.
   - **Before and after:** the client's file next to the cleaned output, row for row, with changed values highlighted and the merge log.
   - **Export files:** download profiles.csv, events.csv and the supporting files, or everything as one zip.

**Readiness score (0-100):** weighted share of columns confirmed (15), profiles with a usable email (25), profiles with known consent (15), valid events (15), events linked to a person (25) and duplicate pairs decided (5). It reads "Not ready" while any review decision is open. The weights reflect go-live impact and are a design choice, not an industry standard.

A demo-only **accuracy check** scores the agent against each sample's hidden answer key.

## Run it locally

```bash
bash setup.sh          # one-time: creates a virtual environment and installs dependencies
# add your Anthropic API key to .env (copied from .env.example)
bash run_app.sh        # opens the app at http://localhost:8501
```

Without an API key, the app runs in **Demo Replay** mode, replaying Claude's answers from the last real run. `bash run_all.sh` runs the whole pipeline in the terminal with scores.

## Google Drive import (optional)

Users can add a client's files straight from Google Drive. Sign-in uses Google's narrow `drive.file` permission: the app can open only the files the user selects in Google's file picker, and nothing else in their Drive. Google Sheets and Excel files come in as CSV (first tab). Credentials live only in the browser session's memory and are never saved; on the public demo, imported files are deleted with the session, like uploads. Without the settings below, the app just offers uploads from the computer.

It needs its own Google Cloud project with the Drive API and Google Picker API turned on, a web OAuth client and a Picker API key. See [PRIVACY.md](PRIVACY.md) for how data is handled.

- **Hosted (Streamlit secrets):**
  ```toml
  [google_oauth]
  client_id = "..."
  client_secret = "..."
  redirect_uri = "https://data-on-boarding-agent.streamlit.app"
  picker_api_key = "..."
  ```
- **Local (.env):** `GOOGLE_OAUTH_CLIENT_FILE` (path to the OAuth client JSON from Google Cloud; `google_oauth_client*.json` is gitignored) and `GOOGLE_PICKER_API_KEY`. The redirect defaults to `http://localhost:8501`.
- **Google Cloud console:** add the app's URL under the OAuth client's authorized JavaScript origins and redirect URIs, and to the Picker API key's website restrictions if it has any.

## Project structure

| File | Role |
| --- | --- |
| `generate_data.py` | Retail sample: messy exports, clean truth and answer key |
| `generate_datasets.py` | Ed tech, ad tech and health tech samples, built the same way |
| `datasets/` | The four samples: files, answer keys, and saved AI answers from real API runs |
| `paths.py` | Where each client's files and results live (`clients/<client>/`) |
| `schema.py` | Core target schema plus per-client custom fields |
| `mapper.py` | Column profiling, Claude mapping, competing-column guardrail |
| `checks.py` | Value standardizing and quality checks (no AI) |
| `match.py` | Duplicate matching, survivorship, merge log, event linking |
| `report.py` | Readiness report, grounded in the pipeline's results |
| `readiness.py` | Readiness score and breakdown |
| `review_store.py` | Human review decisions, applied on every run |
| `app.py` | Streamlit app |
| `gdrive.py`, `picker_component/` | Optional Google Drive import: sign-in, Google's file picker, CSV conversion |
| `score.py` | Scorecard against a sample's answer key |
| `docs/BUILD_LOG.md` | Phase-by-phase notes, including what changed after each real run and why |
