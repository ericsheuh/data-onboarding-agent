# Data Readiness Report: Health Tech Demo

## 1. Bottom line
We can go live on profiles and events once the customer acknowledges the sensitive-notes exclusion. Anything that depends on consent (email, SMS, marketing) should wait until consent is confirmed, because 141 of 366 unified profiles have unknown or conflicting opt-in. No duplicate pairs are waiting on review.

## 2. Needs the customer's action (ranked by go-live impact)

1. **Consent unclear.** 12 clinic A rows have blank opt-in, and 141 profiles are flagged for consent review in total. We did not assume consent.
   - *Why it matters:* messaging these people without consent is a compliance risk.
   - *Ask:* confirm each person's opt-in status, or confirm that unknown should be treated as not opted in.
2. **Personal and health details in free-text notes.** 24 clinic B rows. We excluded the notes from the load.
   - *Why it matters:* this is sensitive data that should not sit in marketing notes fields.
   - *Ask:* acknowledge the exclusion, and tell us whether the notes should be cleaned at source or resent without personal data.
3. **Future-dated events.** 11 appointment events are dated in 2027 (for example Aug 21, 2027) and are held back.
   - *Why it matters:* they are missing from timelines and triggers until resolved.
   - *Ask:* confirm whether these are real scheduled appointments or date errors, and send corrected dates if they are errors.
4. **Missing emails.** 32 clinic A records have no email, so they can't be matched or contacted by email.
   - *Ask:* send emails where you have them.
5. **Invalid emails.** 5 clinic B addresses are malformed (for example "corey.murillo976 at outlook.com"). We set them to blank.
   - *Ask:* send the correct addresses.

## 3. Needs our team's decision

- **Duplicate pairs awaiting review:** none (0).
- **20 unlinked events** have no usable identifier or an unknown person. *Recommendation:* review them. If the customer can supply the identifiers, link them. Otherwise load them as unlinked, or exclude them, and tell the customer which.
- **Profiles with no email (clinic A).** *Recommendation:* load them, but keep them out of email channels until an address is supplied.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Dates not in ISO 8601 | 1,959 | Converted, assumed UTC if no zone |
| Phone numbers | 439 | Converted to E.164 |
| Consent codes (Y/N) | 225 | Converted to true/false |
| Two-digit birth years | 97 | Moved back 100 years |
| Names in "Last, First" | 237 | Reordered to First Last |
| Event names | 1,520 | Translated to standard event types |
| Person records to unified profiles | 439 → 366 | 73 of 79 candidate pairs merged, 6 kept separate |
| Events staged | 1,509 | 11 held back |
| Events linked by person ID | 1,489 | Linked |
| Events unlinked | 20 | No usable identifier or unknown person |
| Ambiguous links | 0 | None |

## 5. Assumptions to confirm

- **Time zone.** All source times were treated as UTC. If the clinics recorded local time, appointment times will be shifted. Please confirm the zone.
- **Birth years.** 97 two-digit birth years that read as future dates were moved back 100 years (for example 05/23/63 became 1963). Please confirm this is correct.
- **Consent.** Blank consent is treated as unknown, not as opted in.