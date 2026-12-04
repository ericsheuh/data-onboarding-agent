# Data Readiness Report

## 1. Bottom line
We can go live on the staged data: 500 unified profiles and 3,423 events. Consent is the one gating item. 24 profiles have unknown or conflicting opt-in, and we will not message them until the customer confirms. Missing emails and 37 held-back events reduce coverage but do not block launch.

## 2. Needs the customer's action (ranked by go-live impact)

1. **Unknown consent.** 28 CRM records have a blank opt-in, and 24 profiles are flagged for consent review. Messaging without consent is a compliance risk, so we have not assumed a value. **Ask:** send the opt-in status (true/false) and the source for each flagged record.
2. **Missing emails.** 80 CRM records have no email. 291 events are still unmatched, and some of these are unknown visitors. Without an email, these people can't be tied to their activity, which weakens segments and reporting. **Ask:** supply emails for the 80 records, or confirm they don't exist.
3. **Held-back events.** 37 web events are held back.
   - 25 have future timestamps (e.g. 1828677675).
   - 12 have negative amounts with no refund flag (e.g. -$29.55).
   
   Until resolved, these would distort revenue and timelines. **Ask:** confirm whether the timestamps are errors or a different time format, and whether the negative amounts are refunds.
4. **Invalid emails.** 14 emails are invalid (e.g. "gmial.com" typos) and were blanked. Those contacts are unreachable and unmatched by email. **Ask:** send corrected addresses, or confirm we may correct obvious typos such as gmial.com to gmail.com.
5. **Personal data in ticket notes.** 15 support tickets have a date of birth or phone number in free-text notes. We excluded the notes from the load. **Ask:** acknowledge this, and confirm whether the notes are needed in another form or should be cleaned at source.

## 3. Needs our team's decision
- **Duplicate pairs awaiting review:** none. All 15 pairs were decided (10 merged, 5 kept separate).
- **36 ambiguous events on shared household emails.** **Recommendation:** leave them unlinked. Guessing the person would corrupt profiles, and email alone must not be used to merge.
- **The 37 held-back events.** **Recommendation:** keep them out of the load until the customer answers item 3 above.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Dates | 3,970 | Converted to ISO 8601 |
| Revenue text | 455 | Converted to number |
| Phones | 910 | Converted to E.164 |
| Status codes | 510 | Translated to lifecycle value |
| Opt-in codes | 482 | Converted to true/false |
| Event names | 3,060 | Translated to standard types |
| Email case | 1,079 | Lowercased |
| State codes | 343 | Converted to 2-letter codes |
| ZIP codes | 93 | Padded to 5 digits |
| Duplicate pairs | 15 | 10 merged, 5 kept separate |
| Profiles | 510 → 500 | Unified; 5 have alternate emails kept |
| Events linked by email | 2,702 | Linked |
| Events linked by ticket phone | 387 | Recovered |
| Events linked by household email + ticket name | 7 | Linked |
| Events unlinked | 327 | 291 unmatched, 36 ambiguous |
| Events held back | 37 | Held for review |
| Ticket notes | 15 | Excluded from load |

## 5. Assumptions to confirm
- All source times are UTC. This affects all 3,970 converted date values.
- Phone numbers without a country code were converted to E.164, which requires assuming a country (presumably US). Please confirm.
- Revenue amounts are in USD ($ symbol).
- Status mapping (A / Active / 1 → active lifecycle value) is correct.
- The 5 pairs kept separate are different people sharing household emails.
- The 10 merged pairs are true duplicates.