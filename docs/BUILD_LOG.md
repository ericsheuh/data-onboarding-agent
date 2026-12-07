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


---

## Real runs on the three new industries, and what changed

- **Results:** no false merges, no confident mistakes, and no event linked to the wrong person
  in any industry. Planted problems were caught across the board.
- **Must-review guardrail:** Claude mapped person IDs, hashed emails and consent columns
  correctly but with high confidence, so none reached a person. Those are the costliest
  mistakes, so any column mapped to `person_ref`, `email_sha256`, `alternate_emails` or
  `marketing_opt_in` now always goes to review.
- **The answer key was wrong, not the agent:** health tech's key said `copay` maps to revenue.
  Claude left it out ("copays are not purchases"), and the reviewer kept it as a custom
  field, `copay_amount`. The schema defines revenue as purchases only, so the key was fixed.
- **Stricter scorer:** a custom field now counts as correct only where no core field was
  expected; before, any custom-field mapping counted as correct.
- **Safe client names:** a suggested name with "/" ("Retail / CDP demo") created nested
  folders and duplicate "Retail" clients. Names are now cleaned, and the original default
  client was renamed "Retail demo".
