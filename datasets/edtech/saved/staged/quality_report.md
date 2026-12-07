# Data Readiness Report: Ed Tech Demo

## 1. Bottom line
We can go live on the staged data: 2,407 events, of which 2,382 are linked to a person, and 304 unified profiles. Nothing in the pipeline is blocking. Consent is unknown on 20 profiles, so those people should not be messaged until the customer confirms it. 18 held-back events and 25 unlinked events also need customer input.

## 2. Needs the customer's action (ranked by go-live impact)

1. **Unclear consent (21 student records, 20 profiles flagged).**
   - **Why it matters:** we did not assume consent, so these people can't be contacted without legal risk.
   - **Ask:** send confirmed opt-in status (yes/no) for each person on the list we will provide.
2. **Unlinked events (25).**
   - **Why it matters:** they have no usable identifier or belong to an unknown person, so their activity won't show on any profile.
   - **Ask:** tell us whether these people are missing from the SIS/LMS exports, and send the missing IDs or records.
3. **Missing emails (28 student records).**
   - **Why it matters:** these records can't be matched by email, which weakens matching and outreach.
   - **Ask:** supply emails from your source system, or confirm none exist.
4. **Future-dated events (18, all dated 2027, held back).**
   - **Why it matters:** they are excluded from reporting until the dates are corrected.
   - **Ask:** confirm the correct dates, or tell us to discard them.
5. **Invalid emails (3, now blank).** Examples are missing the "@", such as `mark.richardson700lincolnusd.org`.
   - **Why it matters:** these people have no email on file.
   - **Ask:** send the corrected addresses.

## 3. Needs our team's decision
- **Duplicate pairs awaiting review:** none (0). No shared-email-different-person cases were found either.
- **Go-live with partial data.** Recommendation: go live now, suppress the 20 consent-flagged profiles from messaging, and keep the 18 events held and the 25 unlinked events out of profiles until the customer responds.
- **Follow-up.** Recommendation: send the customer lists for items 1–5, and reprocess when they reply.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Date/time format | 2,737 rows | Converted to ISO 8601 |
| Phone format | 312 | Converted to E.164 |
| Status code | 312 | Translated to lifecycle value |
| Consent code | 291 | Converted to true/false |
| Event type | 1,484 | Translated to standard type |
| Name "Last, First" | 132 | Reordered to First Last |
| Email case/spaces | 53 | Lowercased |
| Invalid email | 3 | Set to blank |
| Duplicate pairs examined | 424 | 272 merged, 152 kept separate, 0 awaiting review |
| Person records to profiles | 570 → 304 | Unified |
| Events staged | 2,407 | 18 future-dated events held back |
| Events linked | 2,382 | Linked by ID to a person record |

## 5. Assumptions to confirm
- **Time zone:** times without a zone were assumed UTC. Please confirm the source systems' actual time zone.
- **Date order:** the examples we saw are month-first (09/29/2017). Please confirm this applies to all dates.
- **Phone numbers:** some had no country code (e.g. `422.351.2973`). Please confirm the country they should be treated as.
- **Status codes:** please confirm our translation of codes such as "E" and "Pre-Reg" to lifecycle values.
- **Consent codes:** please confirm Y/N means opt-in yes/no.