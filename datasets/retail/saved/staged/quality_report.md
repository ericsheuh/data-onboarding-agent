# Data Readiness Report: Retail CDP Onboarding

## 1. Bottom line
We can load now, but we should not activate marketing until consent is confirmed for the profiles with unknown opt-in (24 profiles). Other blockers: 15 support tickets contain sensitive personal data, which we are excluding and the customer must be told about, and 327 staged events are still unlinked to a person.

## 2. Needs the customer's action
1. **Consent unknown:** 28 CRM records (24 profiles flagged for review).
   - *Why it matters:* We won't assume consent, so these people can't be messaged without legal exposure.
   - *Ask:* Send confirmed opt-in status, with source and date, for each person on our list.
2. **Sensitive data in ticket notes:** 15 tickets contain date of birth, phone or health details.
   - *Why it matters:* Loading this creates compliance risk.
   - *Ask:* Acknowledge the exclusion and tell us whether agents should stop entering this in free text.
3. **Unlinked events:** 291 unmatched, 36 ambiguous (shared email, no name).
   - *Why it matters:* This activity can't be attributed to a customer, so profiles and segments are incomplete. No events linked by ID.
   - *Ask:* Add a customer ID to the event and ticket exports, matching your CRM, and supply names or IDs for the shared-email events.
4. **Missing emails:** 80 CRM records.
   - *Why it matters:* Without email, matching depends on phone. 381 events were recovered that way.
   - *Ask:* Provide emails where you have them.
5. **Events held back:** 37 web events (25 with future timestamps, 12 with negative amounts and no refund flag).
   - *Why it matters:* Purchase history and revenue are incomplete until they are resolved.
   - *Ask:* Tell us whether the future timestamps are a unit or clock error (examples look like Unix epoch values), and whether the negative amounts are refunds.
6. **Invalid emails:** 14 (e.g. `@gmial.com`), now blank.
   - *Why it matters:* Those people are unreachable and unmatched by email.
   - *Ask:* Send corrected addresses.

## 3. Needs our team's decision
- **Duplicate pairs awaiting review:** none. All 15 pairs are resolved (10 merged, 5 kept separate).
- **Sensitive tickets:** the 3,423 staged events appear to include all 400 tickets. *Recommendation:* verify the 15 flagged notes are excluded from the load before go-live.
- **36 ambiguous events:** *Recommendation:* leave unlinked rather than guess between people sharing an email.
- **Phased go-live:** *Recommendation:* load now, and keep the 24 consent-review profiles out of activation until confirmed.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Date/time formats | 3,970 | Converted to ISO 8601 |
| Amounts stored as text | 455 | Converted to numbers |
| Phone formats | 910 | Converted to E.164 |
| Status codes | 510 | Translated to lifecycle values |
| Consent codes | 482 | Converted to true/false |
| Event names | 3,060 | Translated to standard types |
| Email case/spaces | 1,079 | Lowercased |
| State codes | 343 | Converted to 2-letter codes |
| ZIP codes | 93 | Padded to 5 digits |
| Duplicate pairs | 15 | 10 merged, 5 kept separate (shared emails, different people) |
| Person records | 510 | Unified into 500 profiles; 5 profiles keep alternate emails |
| Events staged | 3,423 | 37 held back |
| Linked by email | 2,702 | Matched to a person |
| Linked via phone (person had no email) | 381 | Matched to a person |
| Linked by phone (event had only a phone) | 6 | Matched to a person |
| Linked via shared email + name | 7 | Matched to a person |

## 5. Assumptions to confirm
- All source times are UTC.
- Dates are US month/day/year (e.g. 06/22/1969).
- Phone numbers and ZIP codes are US formats.
- Status codes (A, Active, 1) all mean the same active lifecycle value.
- Codes such as yes/Y mean opted in, and no means opted out. Blank consent stays unknown.