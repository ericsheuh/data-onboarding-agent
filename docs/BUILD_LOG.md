# Build log: Data Onboarding Agent

Phase-by-phase notes from building the project, including what changed after each real API run and why. For the overview, see the [README](../README.md).

## Phase 1: Synthetic data

All data here is fake, generated with the Faker library. No real customer data is used.

## Run it
```
pip install faker pandas
python generate_data.py
```
The script uses a fixed seed (42), so the same files come out every time.

## What it produces

### `data/messy/` — what a "customer" hands over (the agent sees only these)
| File | Pretends to be | Rows |
| --- | --- | --- |
| crm_contacts.csv | CRM contact export | 510 (500 people + 10 duplicates) |
| web_events.csv | Website/app event log | 3,060 (3,000 real + 60 orphans) |
| support_tickets.csv | Helpdesk export | 400 |

### `data/truth/` — the right answers (the agent never sees these; used for scoring)
| File | What it holds |
| --- | --- |
| profiles.csv | 500 clean people in the target schema |
| events.csv | 3,363 clean, valid events in the target schema |
| mapping_key.csv | Correct source column → target field for every column |
| record_lineage.csv | Which true person each source row belongs to (blank = no one) |
| planted_rows.csv | Every row affected by each planted issue |
| answer_key.csv | The 20 planted issues with category, severity and affected row counts |

## How scoring will work (Phase 2+)
- **Mapping accuracy:** compare the agent's mappings to `mapping_key.csv`.
- **Issues caught:** compare the issues the agent reports to `answer_key.csv`.
- **Duplicate matching:** compare the agent's merges to `record_lineage.csv`. Two rows should merge only if they share a `true_profile_id`. The household pairs (issue 19) share an email but are different people.

---

# Phase 2: Field mapping

## Run it
```
pip install anthropic
export ANTHROPIC_API_KEY=sk-...     # from console.anthropic.com
python mapper.py                    # profiles each file, asks Claude, writes mappings/
python score_mapping.py             # grades the mapping against the answer key
```
`python mapper.py --offline` re-uses the saved responses in `mappings/` without calling the API.
Set `CLAUDE_MODEL` to try a different model.

## How it works
1. **Profile (Python, no AI):** for every column, count how full it is and how many distinct values it has, take 8 sample values, and test simple patterns (email-like, phone-like, date formats, Unix epoch, money text).
2. **Map (Claude):** send the target schema plus the column profiles. Claude returns a target field, a confidence level, a one-line reason and the value problems for each column. Answers outside the allowed field list are rejected.
3. **Route:** high-confidence mappings are accepted; medium and low go to a human review queue.
4. **Score:** compare to `data/truth/mapping_key.csv` for accuracy, check the tricky columns were routed to review, and count confident mistakes (wrong but marked high).

## Outputs (`mappings/`)
| File | What it holds |
| --- | --- |
| proposed_mapping.csv | Every column's mapping, confidence, status, reason and value issues |
| mapping_scorecard.csv | The same, joined to the answer key with a correct/incorrect flag |
| *.prompt.txt | The exact prompt sent for each file |
| *.response.json | The model's raw answer for each file |

---

# Phase 3: Quality checks and standardizing

## Run it
```
python checks.py            # Python: clean every value, log every problem -> staged/
python report.py            # Claude: write the ranked readiness report (needs API key)
python report.py --offline  # show the saved report without calling the API
python score_quality.py     # grade detections against the planted issues
```
## How it works
- **Python does everything with one right answer:** date and phone formats, state codes, ZIP padding, status and opt-in translation, revenue parsing, future dates, negative amounts, and a scan of every support note for personal data.
- **Claude does the judgment:** ranks issues by impact on go-live, explains them in business terms, and separates what the customer must do from what our team decides.
- **Nothing is guessed:** blank opt-ins stay unknown, typo'd emails are flagged not auto-corrected, and invalid events are held back instead of loaded.

## Results
13 of 13 in-scope planted issues detected, 100% of planted rows flagged.
Extra flags are explained, not errors:
- **Issue 12 (+5):** the 5 duplicate CRM rows planted without an email are also correctly flagged as missing email.
- **Issue 13 (+619):** events from real customers whose CRM record has no usable email. They look unmatched today; Phase 4 tries to recover them through phone and name.

## Outputs (`staged/`)
| File | What it holds |
| --- | --- |
| profiles_staged.csv | 510 cleaned CRM records (duplicates not yet merged) |
| events_staged.csv | 3,423 cleaned events ready for matching |
| events_held_back.csv | 37 events held back (future dates, negative amounts) |
| issues.csv | Every problem found, row by row |
| issue_summary.csv | Problems grouped by check, ranked by severity |
| quality_report.md | Claude's readiness report for the customer and team |
| quality_scorecard.csv | Detection results vs. the answer key |

---

# Phase 4: Duplicate matching and event linking

## Run it
```
python match.py              # find candidate pairs, decide merges, build profiles, link events
python match.py --offline    # re-use saved merge decisions (no API call)
python score_matching.py     # grade against the truth
```
## How it works
1. **Find candidates (Python):** only compare records that share an email, a phone, or a last name + birth date ("blocking"). 510 records would mean 130,000 possible pairs; blocking narrows it to 15.
2. **Decide:** rules auto-merge only when everything agrees. Everything in between goes to Claude, which answers merge, separate or review. Only a high-confidence "merge" merges; anything less waits for a person, because a false merge is worse than a missed one.
3. **Build profiles:** merged records become one profile with a new ID. For each field the most complete value wins, the earliest created date wins, and **conflicting consent becomes unknown**, never silently picked.
4. **Link events:** by email first. For customers with no CRM email, match support tickets by phone, learn their email from the ticket, then link their web events with it. Household emails are resolved by the name on the ticket; web events on a household email stay unassigned, because there's no way to tell who it was.

## Results
| Measure | Result |
| --- | --- |
| Real people → unified profiles | 500 → 500, all exactly right |
| False merges | 0 |
| Nickname duplicates merged (issue 17) | 10 of 10 |
| Household pairs kept separate (issue 19) | 5 of 5 |
| Events linked to the right person | 3,096 of 3,363 (92.1%) |
| Events linked to the wrong person | 0 |
| Events recovered via support-ticket phone | 387 (all correct) |
| True orphans left unlinked | 60 of 60 |

The 267 events still unlinked are honest gaps: 36 web events on a shared household email
(no way to tell which person), and 231 from customers with no usable email and no support
ticket to recover one from. The fix is a customer action: re-export those contacts with email.

## Outputs (`matched/`)
| File | What it holds |
| --- | --- |
| profiles.csv | 500 unified profiles in the target schema, with source IDs and a consent-review flag |
| events.csv | All staged events with the profile they belong to and how they were linked |
| pair_decisions.csv | Every candidate pair, the evidence, the decision and who made it |
| pairs.prompt.txt / pairs.response.json | The exact prompt and the model's answers |

## Guardrail: competing columns (added after the first real API run)
The first real run mapped every column correctly, but Claude marked `Created` and
`Last_Modified` as **high** confidence, so neither went to human review, even though they
compete for the same field. A model can be confidently right on one file and confidently
wrong on the next, so `mapper.py` now adds a rule on top of the model's confidence:

- Each column gets a **value type** from the profiler (e.g. `slash_datetime`, `email_like`, `unix_epoch`).
- If two or more columns in a file share a value type and at least one is mapped to a real field, **all of them go to review**, whatever confidence the model gave.
- `DOB` (date only) is not grouped with `Created`/`Last_Modified` (date + time), so true one-of-a-kind columns aren't over-flagged.

Result on the real API responses: tricky columns routed to review went from 1 of 3 to 3 of 3,
with mapping accuracy unchanged at 26 of 26.

## Report grounded in matching results (added after the first real API run)
The first real run produced the readiness report *before* duplicate matching. Without those
results, Claude recommended "merge duplicates on lowercased email", which would have merged
the five household pairs (different people sharing one email).

The report now runs **last**, and `report.py` passes it what matching actually did: pairs
merged, kept separate (including the shared household emails), and still awaiting review;
events recovered through support-ticket phone matches; and what remains unlinked. The prompt
also tells Claude to report the outcome of steps already done rather than recommend them.
The lesson: an AI summary is only as good as the facts it's given.

---

# Phase 5: The app

## Run it locally
```
bash run_app.sh
```
Your browser opens at http://localhost:8501. Press Ctrl + C in Terminal to stop it.

## What's on screen
- **Readiness score** (0-100) with a breakdown: mapping confirmed, contactable profiles, consent known, valid events, events linked, duplicate pairs decided. It can only say **Ready** when nothing is waiting on a person.
- **Review queue**: approve or change flagged column mappings, and merge or keep separate the possible duplicates, shown side by side with Claude's reasoning. Click **Apply my decisions** to re-run the affected steps.
- **Readiness report**: Claude's report for the customer and team.
- **Before / after**: the customer's messy files next to the clean output.
- **Scorecard (demo)**: results against the synthetic answer key.

**AI mode** in the sidebar: *Live* calls Claude (a few cents per run); *Saved* replays the last AI answers for free, which is handy for practicing a demo.

## How review decisions work
Decisions are saved in `reviews.json` and applied by the pipeline on every run, so they survive re-runs: `mapper.py` applies column decisions after the guardrail, `match.py` applies duplicate decisions after Claude's. A person's decision always wins. Applying decisions re-uses Claude's saved answers, so only the person's choices change.

## Readiness score
`python readiness.py` prints the score and breakdown. Weights reflect go-live impact:
identity (30) and contactability (25) decide whether the platform is useful at all, consent (15)
decides whether you can message people, event validity (15) protects reporting, and mapping (15)
is usually quick to fix.

## Clients and custom fields
Every client shares the same **core schema** (email, phone, name, consent, event type, ...),
because matching, consent and reporting depend on it. On top of that, each client can have
**custom fields** for whatever matters to their business, like a ticket category or device type.

- **Pick or create a client** in the sidebar. Each client keeps its own custom fields and its own review decisions, in `clients/<client>/schema.json` and `clients/<client>/reviews.json`.
- **Target schema tab:** see the client's custom fields (and how many rows each filled), remove them, add any left-out column as a custom field in one click, or create one by hand. Core fields are shown read-only.
- **Review queue:** a left-out column gets a **Keep as custom field** button, with Claude's suggested name, table and type.
- **Claude suggests custom fields:** when a column doesn't fit the schema but looks useful (a category, a device type), the mapper suggests a custom field instead of only answering "ignore".
- **Personal data stays out:** columns where the checks found personal data (e.g. support notes with dates of birth) can't be added as custom fields.
- Custom values are carried through to the final `matched/profiles.csv` and `matched/events.csv`, lightly cleaned by type (text trimmed, numbers parsed, yes/no turned into true/false).

**Demo idea:** Client A runs on the core schema; Client B keeps `category` and `device` as custom fields. Same engine, same files, different output.

## Merged profiles: primary email, alternate emails and the merge log
When duplicate records are merged and disagree, nothing is silently dropped:
- **Primary email** = the address the person actually uses most in their web and support activity. On a tie, the record with the full first name wins (Margaret over Peggy).
- **`alternate_emails`** (core profile field) keeps the other addresses, separated by `|`. It also captures a different email found on a support ticket for someone who already has one.
- **First name** keeps the full form (Jonathan over Jon); **created date** keeps the earliest; **conflicting consent** becomes unknown until the customer confirms.
- **`matched/merge_log.csv`** records every disagreement: profile, field, value kept, values set aside, and the rule that decided it. It's viewable in the app under Before / after → Merge log.


---

## Any client's files, and three more industries

The pipeline was first built around three retail practice files, with shortcuts that assumed
their names and formats. To onboard any data:

- **Per-client files and results.** Each client has its own folder (`clients/<client>/`) with
  its files, which file holds people vs. events, custom fields, review decisions and results.
  Switching clients no longer re-runs anything.
- **Cleaning driven by the mapping.** If a column maps to `phone`, the phone rules apply,
  whatever the file is called. Date formats are detected from the values (ISO, US slashes,
  two-digit years, "05-Mar-2026", Unix time, time zones). A two-digit birth year that reads as
  the future is moved back 100 years and logged.
- **More ways to link events to people:** an ID that points to a person record (student ID,
  MRN), a SHA-256 hashed email (common in ad tech), or a phone number alone (in-store sales).
- **A siblings rule:** pairs with a different first name *and* a different birth date are
  separated without asking Claude; twins and nicknames still go to Claude. Ed tech went from
  178 pairs sent to Claude to 60.
- **Three new sample datasets** with planted problems and answer keys: ed tech, ad tech and
  health tech. Health tech was chosen over finance because "two patients must never be merged"
  is the hardest identity case.
- **One scorecard (`score.py`)** for any sample; uploaded data has no answer key, so the review
  queue and readiness score judge it.

Tested end to end with test-only stand-in answers built from each answer key: mapping,
issue detection and linking all score correctly, with no false merges. The new samples'
saved AI answers come from their first real Live run.

## 2026-12-07 · App reorganized into a 6-step workflow
- Replaced the six tabs with a numbered step bar that follows the onboarding order: 1 Add data, 2 Target schema, 3 Run agent, 4 Review, 5 Check results, 6 Readiness report. Each step shows ✓ when done and has Back / Next buttons.
- "Run" moved from the sidebar into Step 3, with a short summary of what the run found.
- Target schema now comes before the run, and works before any run (custom fields can be filled from any source column).
- Applying review decisions is part of leaving Step 4 ("Apply and continue"), so it can't be forgotten.
- Loading a sample now creates the client and goes to Step 2 instead of running right away.
- Readiness score sits in the header; the full breakdown and report are in Step 6.
- Scorecard renamed "Accuracy check (demo)" and moved to the sidebar. The sidebar keeps only the client picker, AI mode, accuracy check and reset.
- A "Next up" pointer appears when you're on a different step from the one waiting for you.

## 2026-12-07 · Clearer actions on every step
- Every step opens with a "What to do here" box: Required / Optional / Done, one or two lines of instructions, and that step's one main button.
- One main (blue) button per screen; everything else is quiet. Review cards' Yes buttons are no longer competing main buttons.
- Step bar restyled as progress: green ✓ = done, blue outline = current step, faded = ahead. The "Next up" banner was removed.
- Step 1 split into Option A (use a sample, creates a new client) and Option B (upload your own files).
- Review shows "X of Y decided" with a progress bar, and the Apply button sits at both the top and the bottom.
- The readiness score in the header says "Not ready yet: N decision(s) open" until Review is finished.

## 2026-12-07 · Left column merged into the steps
- Removed the sidebar. The title and description are now the page header.
- Step 1 now holds the client choice: "Work on an existing client" (pick from a list, see and add files) or "Start a new client", then "Use a sample dataset" or "Upload my own files". Duplicate client names are blocked.
- The AI setting moved to Step 3 in plain words: "Demo replay (free)" or "Call Claude live". Without an API key it just says the app is in demo replay mode. The passcode still guards live runs on the hosted link.
- "Reset review decisions" moved to the bottom of Step 4 under "Advanced", and now needs a confirmation tick.
- "Accuracy check (demo)" moved to the bottom of Step 6 (sample clients only).

## 2026-12-07 · Workflow steps moved to the left navigation
- The six steps now sit in a left-hand navigation bar, in order: 1. Add Data, 2. Target Schema, 3. Run Agent, 4. Review, 5. Check Results, 6. Readiness Report. Same progress styling (green ✓ done, blue outline current, faded ahead), with the active client shown above the list.

## 2026-12-07 · Step 1 wording, client names and file list
- Step 1 header: "Select an Existing Client or Create a New One". The choice now reads "Existing Client" / "New Client".
- Clients renamed: Retail client, Ad Tech client, Ed Tech client, Health Tech client (folders renamed on the Mac; decisions, files and custom fields kept). The default client is now "Retail client", and new clients made from a sample get these names by default.
- A client's files are now in a collapsed "Files for <client> (N)" section, each with Download and Remove.

## 2026-12-07 · New Client = name + upload only
- Removed the "Use a sample dataset" option from New Client. A new client is now created by entering a "New Client Name" and uploading CSV files, then clicking "Create Client and Upload Files".

## 2026-12-07 · Step 1 required fields and labels
- New Client: "New Client Name *" and "Upload Files (.csv) *" are required. Clicking "Create Client and Upload Files" with either missing shows a message under that field (also blocks duplicate names).
- Upload label renamed from "CSV files" to "Upload Files (.csv)" (both New Client and Existing Client).
- Header: "Step 1 · Select an Existing Client or Create a New Client". Choice label: "Choose a Client".

## 2026-12-07 · Step 3 text and AI explanation
- Step 3 subtext is now just the four stages (Map, Clean, Match and link, Write a report).
- "How should the agent use AI?" now explains both options side by side: Demo replay (free, same results every time, best for demos, only for files run live before) and Call Claude live (a few cents, fresh decisions, best for new or changed files, needs an API key / passcode).

## 2026-12-07 · Demo Replay is the default
- "Demo Replay (free)" is now selected by default in Step 3, even when an API key is set up. Choose "Call Claude live" to spend credits.

## 2026-12-07 · Create a new field from a Review card
- Every Review card's "No, choose a different field" now offers "An existing field" or "A new field I name" (name prefilled with Claude's suggestion, plus table and type). "Create field and map" adds it to the client's target schema and records the decision; it lands in the data on Apply.
- Guardrails: a look-alike check warns when the name resembles an existing field (e.g. zip → postal_code, dob → birth_date) and needs a tick to go ahead; columns flagged with personal data can't become custom fields; "Yes, approve" and existing fields stay the first choices.
- schema.py: added CORE_ALIASES and similar_fields().

## 2026-12-07 · Clearer Review questions (From → To)
- Each column card now asks "Should this column be mapped to this target schema field?" (or "...left out of the target schema?") and shows two boxes: FROM · the client's file (source column, file name, example values) → TO · the target schema (field name, what it means, core / custom / linking field).
- Buttons now say "✓ Yes, map it" or "✓ Yes, leave it out". Long example values (like hashed emails) are shortened.

## 2026-12-07 · Duplicate cards match the column cards
- "Possible duplicates" cards now use the same layout as column cards: one clear question ("Should these two records be merged into one person?"), two side-by-side boxes (RECORD 1 / RECORD 2 with source file and ID), each field marked ✓ same / ✗ different / — blank, plus a one-line summary.
- Buttons: "✓ Yes, merge them" / "✗ No, keep them separate"; column cards use "✓ Yes, map it" / "✗ No, choose a different field". Decided cards read "Your decision: …" in the same style.
- Fixed: the "X of Y decided" line at the bottom of Review could show the wrong count.

## 2026-12-07 · Step 7 · Export
- New final step, "7. Export": "Download everything (.zip)" (profiles, events, held-back rows, merge log, column mapping, readiness report and a README), plus separate downloads for profiles.csv and events.csv with row counts and previews, and each supporting file.
- "What happens next": one-time load into the destination system, column_mapping.csv as the spec for an ongoing API integration, and sharing the report with the client.
- If review decisions are still open, a "Heads up" note says the files don't include them yet (download still allowed). Step 6 now leads to Export.

## 2026-12-07 · AI choice as clickable cards
- In Step 3, the two explanation boxes are now the options: click anywhere on a card to select it (blue outline and "✅ Selected"). The separate radio buttons were removed. Demo Replay stays the default.
- Without an API key, the Call Claude live card says "Not available here (no API key)" and clicking it shows a short note instead of switching. The passcode box still appears under the cards when live is chosen on the hosted link.

## 2026-12-07 · Cleaner left navigation
- Removed the checkmarks and green "done" fill: the rules behind them were inconsistent (data present vs. visited vs. review finished).
- The navigation is now a plain numbered list. The current step is outlined in blue. Status shows only where a step needs you: "start here" (no files), "ready to run" (files but no run), "🟠 N open" / "🟠 N to apply" on Review. Before the agent runs, steps 4–7 are faded with a one-line note.

## 2026-12-07 · Core fields editor (Step 2)
- Core fields are now split into 🔒 Locked (11 fields matching, event linking, consent and traceability depend on: profile_id, email, alternate_emails, phone, first_name, last_name, birth_date, source_ids, marketing_opt_in, event_id, event_timestamp) and ✏️ Editable (city, state, postal_code, lifecycle_status, created_at, event_type, revenue, channel).
- "Edit a core field for this client": change what a field means (Claude reads it when mapping), change allowed values for lifecycle_status, event_type and channel, or mark a field "Not used for this client". Saved per client in clients/<client>/schema.json ("core"). "Reset to default" undoes it.
- "Add a core field for all clients": shared fields stored in core_fields.json, added to every client (with the look-alike check).
- Pipeline: values a client allows are kept as is (e.g. a "former" status); event types are matched to the list ignoring underscores (addtocart → add_to_cart); channel is checked against its list; fields marked not used are left out of mapping and output. With default settings, outputs are byte-for-byte identical to before (checked on Retail, Ad Tech and Health Tech).
- "Apply schema changes" button re-applies the data after edits.

## 2026-12-07 · Industry templates
- New templates/ folder with five target-schema templates: General, Retail / eCommerce, Ad Tech / Advertiser audiences, Ed Tech / K-12 (modeled on OneRoster / Ed-Fi), Health Tech / Clinics (modeled on HL7 FHIR). Each sets industry fields, allowed values, translation tables (e.g. "E" → enrolled) and fields not used (revenue for Ed Tech and Health).
- Three layers: universal core (locked) → industry template → client custom fields. A client's own field for the same column wins over a template field, so nothing is duplicated.
- Step 1 New Client: "Industry Template *" is required. Step 2: a template panel shows what the template sets, with "Switch template" and "Reset to template"; template fields are tagged 🏷️; the core table marks values "set by template". Header shows the client's template.
- Mapper: a left-out column whose name matches a template or custom field (e.g. store → store_id, copay → copay_amount) is offered for that field at medium confidence, so a person confirms it.
- Checked on all four samples: accuracy scores the same or better (Health mapping 23/24 → 24/24). Ed Tech statuses now enrolled / withdrawn / applicant and event names standardized (Logged In → login, QuizCompleted → quiz_completed); Ad Tech's two add-to-cart spellings merged.

## 2026-12-07 · One core fields table
- Merged "See all core fields" and "Edit a core field" into one table. Status is the first column: 🔒 locked or ✏️ editable (➕ for fields added for all clients).
- Clicking ✏️ opens an editor under that row: rename the field (used in exported files; the app keeps the standard name internally), change what it means, change allowed values (status, event type, channel), or hide it for this client. Save / Cancel / Reset field (back to the template's setting). Hidden fields are struck through; renamed fields show "core: <name>".
- Export applies renames to profiles.csv, events.csv and column_mapping.csv, and the previews. Names already used by another field are blocked.

## 2026-12-09 · Template fields shown in the schema table
- The Step 2 table is now "Target schema for <client> (N fields)", in three groups: Core fields (🔒 / ✏️), <Template> template fields (🏷️), and Custom fields for this client (✨), each with how many rows are filled. Switching templates now visibly changes the industry group.
- The old card list moved into a collapsed "Remove or check a field" section under "Manage template and custom fields".

## 2026-12-09 · "Modeled on" references for each template
- Each template now lists what it's modeled on, with links and what it borrows: General (common CDP/CRM person-and-event model, e.g. Segment Spec), Retail (Segment Spec Identify and Track), Ad Tech (IAB Tech Lab Data Clean Room standards: DCR Guidance and OPJA), Ed Tech (1EdTech OneRoster, Ed-Fi Data Standard), Health Tech (HL7 FHIR R4 Patient, Appointment and Encounter).
- Shown in the Step 2 template panel (with a note that templates are simplified, not the full standard) and under the template picker in Step 1 New Client.

## 2026-12-09 · Phone field type
- New field type "phone" for custom and shared fields (Step 2 forms and Review cards). Values are cleaned with the same rules as the core phone field: formatted as E.164 (+12125551234), invalid numbers left blank and logged. Tested on Ed Tech's Guardian_Phone (312 numbers in mixed formats standardized).
- Choosing "number" for a phone strips the formatting and treats it as a quantity, which is why it looked wrong. The Type dropdown now explains each format.
- Also fixed: custom "date" fields are now standardized to YYYY-MM-DD (they were kept as typed).

## 2026-12-09 · Rename locked core fields
- Locked fields now show 🔒✏️: clicking opens a rename-only editor ("Field name in exported files", Save / Cancel / Reset name). Meaning, values and hide stay locked.
- Safe because a rename only changes the exported column header (e.g. email → email_address, profile_id → customer_id); the agent keeps the standard name for matching, linking and consent. Names already in use are blocked. Checked in the Step 7 zip.

## 2026-12-09 · Recommended template on the Target Schema page
- The template dropdown is replaced by cards. First, "⭐ Recommended for this data", picked from the client's file and column names (each template has "signals", e.g. student/grade/enroll for Ed Tech, patient/MRN/copay for Health), with the reason ("the files and columns include sis_students.csv, Grade_Lvl…"), what it's modeled on and what it sets. Then "Other templates", each with its description, sources and what it sets.
- Each card has "Use this template"; the template in use shows "✅ In use" and "Reset to template". If the client uses a different template from the recommended one, the recommended card says so.
- Falls back to General when the data doesn't clearly match an industry. Recommendations checked on all four samples (all correct).
- Checked all scripts compile on Python 3.9 (the Mac's version).

## 2026-12-09 · Template cards aligned
- "Other templates" cards now sit in rows of two with equal heights, and each "Use this template" button is pinned to the bottom of its card.

## 2026-12-09 · Simpler layout and honest results
- Every step now has the same shape: header, "What to do" and "What happens" lines, one main (blue) button, and a "More options" switch that reveals the extra tools. The "What to do here" boxes and repeated text are gone; a quiet "← Back" link sits at the bottom.
  - Step 1: choose a client (or create one); files, uploads and Start over under More options. New clients get the recommended template automatically.
  - Step 2: the recommended template + Continue; other templates and the full field table under More options.
  - Step 3: Run (or Continue + Run again) and the results summary; the AI choice under More options.
  - Step 4: progress bar and Apply at the top; only open questions shown; decided items and "start the review over" under More options.
  - Step 5: pick a file and compare; search, row count and merge log under More options.
  - Step 6: score, label and report; score breakdown and accuracy check under More options.
  - Step 7: Download everything (.zip) and what's next; single files and previews under More options.
- Results are labelled "🕘 Results from the last run: <time> · Demo Replay / Claude live" (saved in out/staged/last_run.json).
- Out-of-date warning: if files change after a run → "Run the agent again"; if the schema or template changes → "Update results" (re-applies without new AI calls).
- Step 1 › More options › Start over: clears a client's results (keeps its files and the AI's saved answers; optional tick to clear Review decisions).
- No more auto-run on first visit: the hosted link starts at the workflow and visitors click Run themselves (Demo Replay, free).
- Smaller page title. Tested every step for all four clients, plus run → review → apply, the out-of-date warning and Start over. Compiles on Python 3.9.

## 2026-12-09 · Simpler layout reverted
- Reverted app.py to the previous version (aligned template cards, "What to do here" boxes, full Step 2 page). The "simpler layout and honest results" changes above are no longer in the app.

## 2026-12-09 · Review fixes #1–4 (layout unchanged)
1. All four sample clients always exist: on launch, any missing sample client (Retail, Ad Tech, Ed Tech, Health Tech) is created from its dataset with its template. Existing clients are never touched. The hosted link now shows all four industries.
2. Earlier results are honest: "🕘 Results from the last run: <time> · Demo Replay / Claude live" on Steps 3–7; an out-of-date warning when files change (→ Run again) or the schema/template changes (→ Update results, which replaces the old "Apply schema changes" note and survives a refresh); Step 1 › "🔄 Start over with this client" clears results (keeps files, settings and the AI's saved answers; optional tick to clear Review decisions). No more auto-run on first visit.
3. Readiness can't overstate: the score only appears after a run, and any open review decision makes the label "Not ready - N review decision(s) open".
4. Step 3: the Run / Continue box and the run summary now come before the AI choice cards, so the main action is visible without scrolling.

## 2026-12-09 · Reset all past runs
- Step 1 now has a "🔄 Reset all past runs" button next to the heading. After a confirmation ("Yes, reset everything" / Cancel) it clears the results, scores and Review decisions for every client, so the app starts from scratch. Clients, their files, their schema settings and the AI's saved answers (for Demo Replay) stay.
- Replaces the per-client "Start over" section.

## 2026-12-09 · Removed the "Done" boxes
- Steps 1, 3, 4, 6 and 7 no longer show a "✅ Done · What to do here" box once a step is complete. Only the next action shows (e.g. "Continue to Target schema →"). Step 1 hides Continue while you are creating a new client.

## 2026-12-09 · Removed "In use" label
- The template card the client uses no longer shows "✅ In use"; it shows only its Reset to template button.

## 2026-12-09 · Button renamed
- "Reset to template" is now "Reset Template".

## 2026-12-09 · Other templates as collapsed lines
- "Other templates" are now one collapsed line each (expanders, closed by default). Opening one shows its description, sources, what it sets and its button. The card grid and its alignment CSS were removed.

## 2026-12-09 · One client dropdown in Step 1
- Removed the Existing Client / New Client radio buttons. The Client dropdown lists every client plus "➕ Add a new client"; choosing it opens "New client details" (name, industry template, files) underneath.
- Continue to Target schema now sits right under the dropdown (hidden while adding a new client). Picking another client keeps you on Step 1; a newly created client is selected in the dropdown automatically.

## 2026-12-09 · Removed the client line under the title
- Dropped "Client: <name> · <template> template · sample data (<key>)" from the header on every page. The client is shown in the left navigation and the template in Step 2.

## 2026-12-09 · Remove files for every client
- "🗑 Remove" now shows next to every file in Step 1 › Files for <client>, including the older Retail client that reads the built-in sample directly. The first remove (or upload) gives that client its own copy of the files (paths.own_files), so the built-in sample is never changed.

## 2026-12-09 · No emoji; client names end in "demo"
- Removed emoji and symbols from every button, section label and dropdown option (Reset all past runs, Remove, Run the agent, Yes, map it / No, choose a different field, Download everything (.zip), Accuracy check (demo), Add a new client, etc.), and from headings and status text. The field table's icon buttons are now "Rename" (locked fields) and "Edit"; template and custom rows say "Template" / "Custom". Kept only the ✓ / ✗ same/different marks in the duplicate comparison and the browser-tab icon.
- Widened the field table's first column so "Rename" fits.
- Sample clients renamed: Retail client demo, Ad Tech client demo, Ed Tech client demo, Health Tech client demo (code defaults and the Mac's client folders; files, settings and decisions kept).

## 2026-12-09 · Pencil icons in the field table
- The Rename / Edit buttons in the core fields table are now a plain pencil icon (Streamlit Material icon, not an emoji). Locked fields open the rename-only editor; editable fields open the full editor. Hover text says which.

## 2026-12-09 · Blue only on the selected template
- The recommended template card is outlined in blue only when the client uses it. If the client uses another template, that template's line under Other templates gets the blue outline instead, and the recommended card stays plain.

## 2026-12-09 · Template mini cards
- The industry template section is now five small cards in one row (General, Retail, Ad Tech, Ed Tech, Health Tech), each with a one-line description (new "short" field in each template file). The recommended one is marked "Recommended"; the template in use has the blue outline.
- Clicking a card opens a detail panel underneath: full name, description, why it's recommended (or which template is), what it sets, what it's modeled on, and the "Use this template" / "Reset Template" button. The panel opens on the template in use by default.
- Replaces the large recommended card and the "Other templates" lines. All cards are the same height.

## 2026-12-09 · Recommended by default, Selected marker, clearer buttons
- Starting from scratch uses the recommended template: "Reset all past runs" now also puts each client back on the template recommended for its data (fields the client added are kept), and new clients get the recommended template automatically (the New client form no longer asks for one; change it in Step 2).
- The card in use shows a checkmark icon and "Selected" (Material icon, not an emoji) plus the blue outline.
- "Use this template" is a solid blue button; "Reset Template" is a red-outlined button. Cards are a uniform height.

## 2026-12-09 · Template card indicators repositioned
- "Recommended" now sits at the top right of its card, on the same line as the template name. "Selected" (checkmark icon) sits at the bottom right of the card in use. Cards are a uniform, shorter height.

## 2026-12-09 · Step 2 blurb removed, new template subtext, blue buttons everywhere
- Removed the "Optional · What to do here" box on Step 2; only the "Continue to Run agent →" button remains.
- Industry template subtext: "Choose the industry template that best turns this client's data into your industry's standard, validated format. You can still rename fields and add custom fields if you need to."
- Main (primary) buttons are forced blue in the app's own styling, so they stay blue in dark mode or any Streamlit theme setting (they showed red on the Mac).

## 2026-12-09 - Template cards select on click
- Removed the "Use this template" button. Clicking a template card now selects it for the client (blue outline + "Selected").
- The details panel always shows the selected template. "Reset Template" stays at its top right.

## 2026-12-09 - Reset Template moved to the schema header
- Reset Template now sits on the right of the "Target schema for <client>" header, not in the template details panel.
- It's grayed out until something has changed for this client (core field edits, renames, or template fields). New schema.template_modified() checks this.
- Custom fields don't count as changes, because Reset keeps them.

## 2026-12-09 - Industry template subtext
- New subtext: "Choose the template that matches the client's industry. The agent will map their data into that industry's standard fields and validation rules. If needed, you can add new fields or customize existing ones below."

## 2026-12-09 - Run Agent merged into Target Schema (7 steps -> 6)
- Removed the Run Agent page. Target Schema is now "Check the target schema, then run the agent", with a "Run agent →" button and a Demo Replay / Claude live toggle at the top.
- After a run: "Continue to Review (N) →" plus "Run agent again".
- While it runs, the four steps tick off one at a time (pending, running, done).
- After a run, Review opens with a one-line summary (columns mapped, people merged, events linked, rows held back, decisions open). It stays until you leave Review.
- The sidebar shows 6 steps: Add Data, Target Schema, Review, Check Results, Readiness Report, Export. Internal step ids are unchanged; displayed numbers follow the list.
- The stale-files warning now has a "Run agent again" button that runs right there.

## 2026-12-09 - AI choice as radio buttons
- The Demo Replay / Claude live toggle is now horizontal radio buttons labeled "How the agent uses AI". Demo Replay is the default.
- Hovering the ? icon shows a short description of both options.

## 2026-12-09 - New header subtext
- Subtext under the title: "Turns a new client's messy data exports into clean, standardized, load-ready data, and flags only the decisions that need your review."
- "Demo data is synthetic." moved to the bottom of the sidebar.

## 2026-12-09 - Compact Review rows
- Column decisions are now one compact row each: `source column` → `target field`, file name and reason in small text, and a "Yes, map it" / "Yes, leave out" button.
- Everything else (sample values, field meaning, why it's flagged, Claude's reasoning, Keep as custom field, choose a different field) sits in a closed "Details" expander on the row.
- Duplicate pairs use the same layout: "Name and Name: same person?", the matching / different fields in small text, "Yes, merge" / "No", and the side-by-side records in Details.
- Decided rows show "you chose: ..." with Undo.

## 2026-12-09 - Field dropdown names + blue controls
- The "Map it to" dropdown in Review now shows the field name first, then its meaning (e.g. "lifecycle_status · customer status (lead / active / churned)"). "ignore" shows as "Leave it out (not loaded)".
- Radio buttons, checkboxes, toggles and progress bars are forced blue (#2563eb), whatever the local Streamlit theme says. Selectors cover both newer (stRadioOption) and older (baseweb) markup.

## 2026-12-09 - One Results step (6 steps -> 4)
- Check Results, Readiness Report and Export are now one step, "Step 4 · Results", with three tabs: Readiness report, Before and after, Export files.
- Top of Results: if decisions are open, a "Not ready yet" box with "Go to Review →" and a secondary "Download everything (.zip)". When all are done, "Download everything (.zip)" is the main button.
- The Before and after tab ends with "Something look wrong?" and buttons to Review and Target Schema.
- Review's "Continue", "Apply" and "Skip for now" now go to Results. Old step ids 5 and 7 redirect to Results.
- Sidebar: Add Data, Target Schema, Review, Results.

## 2026-12-09 - UI review fixes
- Header: added "How the demo works: pick a demo client, check the schema and run the agent, answer what it flags, then download the results. About 2 minutes."
- Target Schema: core fields are in a closed "Core fields (N)" section. It opens when you're editing a core field or the client has changes. Template and custom fields stay visible.
- Removed the "Required · What to do here" boxes from Review and Results. Plain text plus buttons instead.
- One wording for open work everywhere (sidebar, header, Results): "N open, M to apply". The readiness label no longer carries a count ("Not ready - review decisions still open").
- Results: the score is no longer repeated inside the Readiness report tab.
- Add Data: removed the duplicate bottom "Next: Target schema" button.
- Review: column rows have a visible "No" button that opens the choose-a-different-field options under the row. Details now only holds information.
- README rewritten for the 4-step flow, the industry templates, Demo Replay and the readiness score.

## 2026-12-10 - Recruiter-readiness pass
- **Separate sessions on the public demo.** Each browser session gets its own copy of the demo clients in a temp folder, cleaned up after 6 hours. Visitors no longer see each other's runs, decisions, client choice, added core fields or uploads.
  - schema.clients_root() / use_clients_root() replace the fixed CLIENTS path. Pipeline scripts get the session folder through ONBOARDING_CLIENTS_DIR. core_fields.json now lives with the clients.
  - Public mode turns on when the app runs from /mount/src (Streamlit Cloud), or when PUBLIC_DEMO=1 is set as an env var or secret. Locally, one shared folder as before.
  - Upload boxes on the public demo say that files stay in the session and to use synthetic data only.
- **Sidebar credit:** "Built by Eric Shia", with LinkedIn, GitHub and "How it works" (the README) links.
- **Add Data** is now the first screen for every visit:
  - a three-part box: The problem / What the agent does / Who it's for;
  - "What the agent is up against": the sample's description, the top planted problems with counts (from truth/planted_checks.csv), and the first rows of the people file.
- **Results:** a "How well did the agent do?" strip for sample clients (columns mapped correctly, tricky columns sent to a person, false merges, events linked correctly), with a link to the full accuracy check. score.py now also writes out/staged/accuracy.json.
- The accuracy check now scores the session's own client (it was missing the session folder).
- Step 1 heading is now sentence case. The sidebar starts collapsed on phones.

## 2026-12-10 - Design decisions tab + score change from review
- Results has a fourth tab, "Design decisions": seven short entries on what the agent does and why (competing-column guardrail, false merge worse than missed, nothing guessed, nothing silently dropped, grounded report, fixed core with flexible templates, answer-key measurement).
- After every full run the readiness score is saved (out/staged/baseline_score.json). Once review decisions are applied, the header score shows the gain (e.g. "+5 from your review"), and the Readiness report tab says "Your review raised the score from 90 to 95." Tested on Retail: 90 → 95.

## 2026-12-10 - Design decisions tab removed
- Removed the Design decisions tab from Results. The decisions stay in the README (linked as "How it works") and in this build log. The score-change display stays.

## 2026-12-10 - Results labels
- "Download everything (.zip)" is now "Download All (.zip)". Tabs are now "Readiness Report", "Before and After", "Export Files".

## 2026-12-10 - Rewrote the intro boxes on Add Data
- The problem / What the agent does / Who it's for rewritten in Eric's wording: more operational and conversational, and shorter.

## 2026-12-10 - Template vs target schema made explicit
- Target Schema sections are now numbered: "1. Choose an industry template" and "2. Review the fields the data will map into".
- Template subtext starts with "Click a card to select it." and names the recommended template ("Based on the file and column names, Ad Tech is recommended and selected for you.").
- Schema caption now opens with "Built from the <template> template you chose above, plus any fields you add or change for <client>."
- At laptop width: a card name no longer splits next to "Recommended" (the tag moves under it), and the Status column is wide enough for "Template".
- Labels: "Continue to Target Schema →", "Run Agent →".

## 2026-12-10 - Capitalization pass
- Rule: Title Case for buttons, tabs, sidebar steps and short form-field labels (e.g. "Run Agent Again", "Yes, Map It", "Field Name"). Sentence case for headings, expanders, captions, messages, metrics, and checkbox/toggle statements. Step and tab names (Add Data, Target Schema, Review, Results) are capitalized when text refers to them.
- 26 button labels and 13 field labels updated; headings were already consistent.

## 2026-12-10 - Final review fixes
- Removed the "How well did the agent do?" box from the top of Results; it raised more questions than it answered for first-time visitors. The accuracy check is still at the bottom of the Readiness Report tab, and the results table is in the README.
- **Two new review rules** in mapper.py (apply_judgment_rules), alongside the competing-column guardrail and must-review fields:
  - splitting one name column into first and last name always goes to a person (the agent is assuming the order);
  - leaving out a free-text column that holds personal data (birth dates, phones, health details) always goes to a person.
  - Effect on routing: Health Tech went from 1 of 3 to 3 of 3 tricky columns sent to review; Retail, Ad Tech and Ed Tech stay at 100%. Review rows: Retail 9 → 11, Ed Tech +1, Health Tech 6 → 8.
- Public demo: "Add a new client" and file uploads are hidden, with a note pointing to the local setup steps. New uploads need a live run, which visitors can't do, so it was a dead end. Locally, nothing changes.
- The readiness report's headings are shrunk so they sit under the page's own headings. readiness_report.md is now described as "The readiness report, ready to share with the client."
- README: notes that uploads are local-only, and includes the live demo link.

## Reference: how field edits affect the accuracy check
The accuracy check grades each source column against the sample's answer key, so the total (e.g. 26 for Retail) never changes.
- **Left-out column turned into a custom field** (Loyalty Tier -> loyalty_tier): correct. The key expected it left out or in a non-core field.
- **Core-field column moved to a custom field** (the real email column -> a custom contact_email): a miss. Matching and linking depend on the core field.
- **Adding a custom field:** doesn't add a column to the score; it only changes where an existing column goes.
- **Renaming a field (pencil):** no effect. Renames only change names in exported files; the agent and the score use standard names internally.
- **Hiding a core field:** can cause a miss. The column that belongs there gets left out instead.
(Also in the docstring at the top of score.py.)

## 2026-12-10 - Uploads back on the public demo, with a passcode note
- Reversed the earlier change: "Add a new client" and file uploads are available on the public demo again.
- On the public demo, a note explains that new files need a Claude live run, which is passcode-protected, with a link to contact Eric Shia on LinkedIn for the passcode. It shows in the new-client form, in "Upload more files", and on Target Schema when a client's files have no saved answers.
- Disabled primary buttons now show gray. The forced-blue style made a disabled Run Agent button look clickable.
- README updated to match.

## 2026-12-10 - Reset removes clients that were never run
- "Reset All Past Runs" now deletes clients you created that were never run: no last run and no saved Claude answers. Demo clients, and clients that have had a live run, are kept (results and decisions cleared as before).
- If the active client is removed, the app switches to Retail client demo.
- The confirmation text says so. Tested: create Test Co → upload → remove file → reset leaves only the four demo clients; a client with saved answers survives.

## 2026-12-10 - Classic portal theme (early-2000s look)
- New theme_classic.css, loaded by app.py right after its global styles:
  - teal desktop, the main area as a gray beveled window, the page title as a navy gradient title bar with _ □ ×;
  - gray raised buttons that look pressed when clicked; primary actions in navy;
  - white beveled panels for cards and review rows, sunken white input fields, raised tabs;
  - yellow tooltip-style messages, segmented navy progress bars, Tahoma/Verdana fonts.
- The sidebar's "Workflow" heading is a title bar, and the current step shows as a pressed button.
- .streamlit/config.toml: base light, navy primary, gray backgrounds, black text. Forcing light mode keeps the look the same for every visitor.
- The accent changed from blue (#2563eb) to navy (#000080) everywhere. The selected template card has a navy frame. Reset Template uses dark red text on a classic button.
- Every bordered container now has a key (win_*) so the theme can style it.
- Fixed: on Streamlit 1.50 (Eric's Mac) the sidebar step numbers vanished, because "1. Add Data" was read as a numbered list. The number is now escaped.
- Checked on Streamlit 1.50 and 1.68, desktop and phone.
- Fix: with Streamlit in dark mode (the viewer's setting, or an app started before the new config loaded), text came out white on the theme's white panels. The theme now sets dark text explicitly in the main window and sidebar (captions dark gray), so it reads the same in light or dark mode. Tested with Streamlit forced to dark on 1.50 and 1.68.
- No more gray text: captions, labels, help icons, metric labels and markdown gray spans are black. The three :gray[...] spans in app.py are now plain or italic text. Placeholders are dark gray. Disabled buttons keep their engraved gray look, since that's how they read as disabled.
- Expander bodies are transparent, so they take the color of what they sit on: gray in the main window (e.g. Target Schema > Core fields, which was plain white) and white inside panels. Scanned every step on 1.50 and 1.68: no gray text left besides the intentional white title bars.

## 2026-12-10 - Theme consistency pass
- Rule: the gray window is the background; content blocks sit in white beveled panels; collapsible sections are framed gray bars.
  - New white panels: the readiness report, Supporting files, What happens next, and Add Data's "What the agent is up against" (problems list and data preview).
- Header: the navy title bar spans the full width; the readiness score sits in its own white panel under it, next to the intro.
- Target Schema: template fields and custom fields are framed sections like core fields (open by default). "Manage template and custom fields" and "Columns the agent left out" are one heading level smaller, under section 2.
- Leftover modern styling themed:
  - data tables: square, gray header row, framed;
  - file upload box: sunken white;
  - small forms: etched group box;
  - radio buttons: empty white circle when not chosen.
- config.toml: Tahoma/Verdana font, Courier New for code, square corners everywhere, gray borders and table headers, classic link blue; Streamlit's blue text is now navy.
- Same font in the template cards; "Recommended for this data" in navy.
- Bottom Back buttons are wider so their labels stay on one line.
- Expander frames are 1px dark gray, so they show on gray and white alike. This fixes the open Details in Review rows, which only showed a left edge.
- Hid the local "Deploy" button.
- Checked every page on Streamlit 1.50 and 1.68.

## 2026-12-10 - Reset All Past Runs only when there's something to reset
- The button is grayed out until a client has run results (last run, a mapping or matched profiles) or Review decisions. Saved Claude answers and the seeded demo report don't count.
- The hover text says "Nothing to reset yet. Run the agent first." Tested: fresh session disabled → after a run enabled → after reset disabled again.

## 2026-12-10 - Steps move from the sidebar to a bar across the top
- The sidebar is gone. Four equal step buttons sit under the header: the current one pressed in, Review and Results faded until the agent runs. Review shows a short count, e.g. "3. Review (6)"; the full status ("5 open, 1 to apply in Review") is the hover text.
- "Client: <name>" (and "Steps 3–4 open up after the agent runs" before a run) sits under the bar.
- The "Built by Eric Shia · LinkedIn · GitHub · How it works" line and "Demo data is synthetic" moved under the intro in the header.
- Sidebar and its open/close arrow are hidden. Content now uses the full width (wider tables). On phones the steps stack at the top instead of hiding behind the sidebar arrow.
- Checked on 1.50 and 1.68 and on a phone-size screen.
- The Problem / What the agent does / Who it's for boxes now sit above the step bar, on Add Data only (the first page), so the pitch comes before the steps.

## 2026-12-10 - Status bar for credits; collapsible About section
- Credits moved from the header to a status bar pinned to the bottom of the screen: Built by Eric Shia | LinkedIn | GitHub | How it works | A portfolio project in Python, Streamlit and Claude | Demo data is synthetic. Beveled gray strip with sunken cells; on phones only the name, LinkedIn and GitHub show.
- The Problem / What the agent does / Who it's for boxes are in a collapsible "About this demo" section (label shortened from "About this demo: the problem, ...") above the step bar, in the same place on every page so the layout no longer jumps between steps. It's open on a visitor's first view and folds into one bar once they move past Add Data (they can reopen it anytime).
- Header tagline: "Cleans and standardizes a client's data so it's ready to load, and flags only the decisions that need your review."

## 2026-12-16 - Step bar as folder tabs
- The four steps are now classic folder tabs, left-aligned and sized to their labels. The current step's tab is taller, bold, and opens into the window below it; a white edge runs under the others, like a classic tab control.
- Review and Results labels are engraved gray until the agent runs.
- "Client: <name>" sits at the right end of the tab row ("Steps 3–4 open after the agent runs" under it before a run).
- On phones the tabs stack as full-edged buttons, with the current step pressed in.
- Checked on Streamlit 1.50 and 1.68 and a phone-size screen.

## Folder tabs: cosmetic fixes
- Moved the client name and "Steps 3–4 open after the agent runs" out of the tab row to a caption just under the tabs, so the tab baseline no longer runs through the text.
- Fixed two stray closing braces in the tab CSS. They were dropping the rules that bold the current tab and gray out "3. Review" before a run.

## Tab panel
- Everything below the folder tabs now sits in one raised panel (white top/left edge, dark bottom/right edge), and the current tab joins into it, like a classic tab control. The tab row's own baseline was removed since the panel's top edge replaces it.

- Removed the panel's white left edge at Eric's request; kept the white top edge and the dark shadow on the right and bottom.
- Fix: that edit also removed the main window's left edge by mistake (same border rule). Restored the window frame; only the tab panel has no left edge.

## Polish pass: classic desktop conventions
- Every step ends in the same wizard bar (etched line, Back on the left, main action on the right), like a classic setup wizard. The main action is also kept at the top of each step.
- Review: Apply is always visible and grayed out until there's a decision to apply, like a Properties window. Skip for Now sits next to it.
- Review rows sit in one sunken white list with compact rows; Details opens in place as a small link.
- Section boxes are now etched group boxes on the gray panel, with titles set into the top edge. White is kept for pickable cards, lists, tables and the report.
- Counts and status said once: section headings lost their "(N open)", the footer counter and run-summary count were removed, the progress bar shows only after the first decision.
- Readiness score moved from the header to the status bar, so the header no longer shifts after a run. Results shows "Readiness score: N/100".
- Small fixes: removed the extra "The report" heading, "Not ready: review decisions still open" label, step and section headings one size smaller.
- Review rows: switched back from the single list to separate raised white cards (Eric preferred cards), kept tighter: less padding, a slim Details bar, smaller gaps.
- Review cards: Details is now a small blue link inside each card instead of a gray bar.
- Main window capped at 1120px wide and centered, so wide screens show teal desktop on both sides. Phones unchanged.

## Type scale and control sizes
- Measured the rendered page: 8 different text sizes, and buttons/tabs about twice as tall as classic Windows controls relative to the text.
- Now one scale: 13px body (base font size set in config.toml, so tables and widgets follow), 12px small print and field-name chips, headings 20 / 17 / 15px in order (fixed "Manage template and custom fields" being larger than its parent section).
- Controls sized to the text: buttons 30px, tabs 28px (open tab 32px), title bar ~32px, expander bars ~30px, dropdowns and text fields 32px.
- Expander arrows are now small classic triangles instead of rounded Material icons.

## Google Drive import
- Add Data now offers "Add Files From: Your Computer / Google Drive" for existing and new clients. The Drive option only appears when Google sign-in is configured (Streamlit secrets [google_oauth] or .env).
- Reuses the RFP Response Agent's approach: OAuth web flow with a signed `state`, popup sign-in handed back to the opening window (new-tab fallback), and Google's file picker as a small component, restyled for the classic theme.
- Narrow `drive.file` scope: only files the user picks. No offline access requested, so the sign-in lasts about an hour and nothing is stored.
- Google Sheets export as CSV (first tab); Excel files convert from their first sheet with values kept as text; CSVs come in as they are. Other file types are skipped with a note.
- New dependencies: google-auth, google-auth-oauthlib, openpyxl.
- Added PRIVACY.md (hosted demo, Drive drive.file scope, Google API Limited Use statement, AI processing) and a Privacy link in the status bar. Upload note now says files are deleted within hours of leaving (the cleanup runs on a 6-hour timer). OAuth client JSON files are gitignored.

## Required fields and Drive logos
- Missing or invalid required fields now say what is missing in red, right under the field, and outline the field in red (new client name and files, custom field names, renames). Replaces the yellow error boxes, which read like a general notice.
- Placeholder text is lighter gray and reads "e.g. Acme Retail", so it does not look like a typed value.
- Google Drive logo on the "Google Drive" option and the "Choose Files from Google Drive" button; Google G logo on "Sign in with Google" (Google branding asks for that exact wording).
- Red field messages are regular weight, and the red outline is the field's normal 2px edge in red (no extra ring).
- Upload box: gray with a dashed edge (the usual drop-zone sign) instead of a white field, and on newer Streamlit (live site) it now says "Drag and drop files here, or [Upload]", since that version only showed the button.
- Upload box (live version): hint, Upload button and size note centered together and wrap on phones, instead of sitting at the left of a wide empty box.
- Client dropdown option renamed from "Add a new client" to "+ New Client".
- "Claude live" renamed to "Claude Live" everywhere (option, notes, README, privacy page; older run records display the new name).
- Template recommendation reason now separates file names (bold) from column names (code chips), so file names no longer read as columns.

## Final pass before moving on
- Bug: a new client always got the General template, because the template was picked before its files were saved. Files are saved first now (verified: a new client with the retail files gets Retail).
- Streamlit pinned: 1.68.0 on Python 3.10+ (the live site), 1.50.0 on Python 3.9 (the Mac), so a Streamlit release can't change the theme's page structure under it.
- Proper plurals instead of "(s)": "Apply 1 Decision", "11 columns waiting", "0 pairs".
- Step 2 sections lost their "1." / "2." numbers (they clashed with the step tabs), and the intro no longer says "step 2 below".
- Heading link icons hidden. Results tabs styled as small folder tabs like the step tabs, open tab joined to the line.
- Accuracy check: one name ("Accuracy Check (Demo Only)" / "Accuracy check (demo only)") and results show on arrival, no extra click.
- New-client form: notes sit above the fields, so it reads name, files, create.
- Results / Before and After: the extra Go to Review / Go to Target Schema buttons became a sentence (Go to Review stays at the top, Back to Review at the bottom).
- Phones: the bottom button bar drops its empty slots, removing the gap above the button.
- Note: Streamlit's test tool (not the app) errors on Results to Review on Streamlit 1.50; the same happens on the previous version, and a real browser run on 1.50 shows no errors.
- "Signed in" popup: rebuilt as a compact dialog. Title bar runs edge to edge with even padding around the text, instead of a large window with a gap above its title.
- Step 2: the AI choice moved into a "Run the agent" box at the bottom, right above the Run Agent button, so the order is template, fields, then run. Before the first run there's no Run Agent at the top any more (the template has to be chosen first); once the agent has run, Continue to Review and Run Agent Again also show at the top.
- New files: the box switches to Claude Live on its own (Demo Replay has nothing to replay) and, while Run Agent is grayed out, says why right there: new files need Claude Live, enter the passcode (or, with no API key, add one). The grayed-out button's tooltip says the same. Run Agent also now enables right after the passcode is typed.
- Red field messages sit snug under their field (about 4px) instead of a full row gap below it.
- New-client form: the "New client details" header and gray box became one italic note with a "Note:" prefix on a light blue tint. Step 2: "Custom fields for [client]" and "Create a custom field" start closed. Passcode field label shortened to "Passcode for Claude Live".
- The "New files need a Claude Live run" notice is now part of the same italic light-blue Note on Step 1 (new-client form and Add more files), instead of a separate yellow box.
- Correction: only the Claude Live message is the italic blue Note; the CSV instructions are back in their gray box as before.

## Desktop-program pass (menu bar, dialogs, spacing measured)
- Menu bar under the title bar: File (New Client, Reset All Past Runs...), View (the four steps), Help (About This Demo..., How It Works, Privacy). Flat words with a thin bevel on hover, pressed in while open; menus are gray raised panels with navy highlighted items, grayed-out items embossed.
- About This Demo and Reset All Past Runs are dialog windows (navy title bar, square close button, OK / Cancel style buttons). About opens once on a visitor's first view, like a welcome window; the About bar and the Reset button left the page.
- Classic gray scrollbars with beveled thumb and arrow buttons; dotted focus rectangle on buttons; navy text selection; small app icon in the title bar; normal arrow cursor on buttons.
- Every framed section has its title in the frame edge, now including the template detail and the new "Columns the agent left out" box (one row per column, sample values cut short).
- Spacing, measured on every page: style-only blocks no longer add an empty gap, a stray spacer was removed, section headings get 24px above and 7px below, everything else is 13px apart, all content on one 18px inset. Step 2 section headings all 17px; the "Recommended" tag is 12px.
- New-client form: Create Client and Add Files sits in the bottom bar. Review shows "Results from the last run" before the run summary, matching Results. Results: the accuracy check sits under the score breakdown, one divider before the bottom bar.
- Known: Streamlit's test tool errors going from Target Schema back to Add Data after a run on Streamlit 1.50 (also on the previous build); a real browser on 1.50 shows no errors.
- Run progress steps no longer say "(Claude)".
- Dropped "About 2 minutes" from the How the demo works line (header and About window).

## Usability fixes (heuristics and accessibility check)
- Red field messages and outlines darkened to #9a0000: 4.9:1 contrast on the gray panel (the old red was 3.7:1, below the 4.5:1 minimum for small text).
- Removed the "_ □ ×" from the title bar: they looked like window buttons but did nothing.
- Remove (a client's file) now asks first in a dialog, like Reset.
- Template cards show the dotted focus rectangle when reached with the keyboard.
- About no longer pops up on arrival; the header says "New here? Help > About This Demo explains the problem it solves and who it's for."
- Bug found while testing: actions started from a dialog's own buttons (Reset, Remove) ran in a partial rerun that, on the public demo, doesn't know the visitor's session folder. The dialogs now hand the action to the full page run, which does it in the right folder. Verified on both Streamlit versions.
- Dialog windows (About, Reset, Remove File) can be dragged by their title bar, like desktop windows. A small script moves the window's outer frame (newer Streamlit wraps the dialog in a clipping frame) and keeps the title bar on screen. Tested open, drag, close, reopen on both Streamlit versions.
- Header: "New here? Help > About This Demo ..." is its own line. The About window no longer repeats "How the demo works" (it stays in the header, where it's needed); About covers the problem, what the agent does and who it's for.
- Header: the hidden drag-script holder no longer adds an empty 13px row under the menu bar; the menu bar has an etched line under it. Menu to text is now one normal 13px gap.
- Etched divider under the "Client: ..." line at the top of every step, matching the one under the menu bar.
