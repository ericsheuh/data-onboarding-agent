# Data Readiness Report: Health Tech Demo

## 1. Bottom line
We can go live on the 366 unified profiles and 1,509 staged events, but not for messaging to everyone. 141 profiles have unknown or conflicting consent, so they must stay out of outreach until the customer confirms. Nothing else blocks loading. The remaining items reduce coverage: 11 events held back, 20 events unlinked, and 37 records with a missing or invalid email.

## 2. Needs the customer's action (ranked by go-live impact)

1. **Consent unknown or conflicting.** 141 profiles are flagged. 12 clinic_a records have a blank opt-in, and we did not assume a value.
   - *Why it matters:* we can't legally message these people, and a wrong guess creates compliance risk.
   - *Ask:* send confirmed opt-in status (yes/no) for these people, with the source of the consent.
2. **Personal and health details in free-text notes.** 24 clinic_b rows contain date of birth, phone or health details. We excluded these from the load.
   - *Why it matters:* sensitive data in notes is a privacy risk, and we won't load it.
   - *Ask:* confirm the notes should stay excluded, and tell us if the information is needed in a structured field instead. Consider cleaning it at the source.
3. **Future-dated events held back.** 11 appointments are dated in 2027 (e.g. Aug 21, 2027).
   - *Why it matters:* they are missing from timelines and reports until released.
   - *Ask:* confirm whether these are real scheduled appointments or date errors, and send corrected dates if they are errors.
4. **Unlinked events.** 20 events have no usable identifier or point to an unknown person.
   - *Why it matters:* this activity doesn't appear on any profile.
   - *Ask:* provide a person ID or email for these events.
5. **Missing emails.** 32 clinic_a records have no email, so they can't be matched by email.
   - *Why it matters:* these people can't be reached by email.
   - *Ask:* supply the emails.
6. **Invalid emails.** 5 clinic_b records have malformed addresses (e.g. "corey.murillo976 at outlook.com"). We set them to blank.
   - *Ask:* confirm the correct addresses.

## 3. Needs our team's decision
- **Duplicate pairs awaiting review:** none. All 79 pairs are decided (73 merged, 6 kept separate).
- **Go-live scope.** *Recommendation:* load all profiles and staged events now. Suppress outreach to the 141 consent-flagged profiles until the customer confirms.
- **Held and unlinked events.** *Recommendation:* keep the 11 held events out until the customer answers. Leave the 20 unlinked events unattached rather than guessing.
- **Custom fields.** No check results were reported for plan_type or copay_amount. *Recommendation:* spot-check that both are populated before launch.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Date/time formats | 1,959 | Converted to ISO 8601 (UTC assumed if no zone) |
| Phone numbers | 439 | Converted to E.164 |
| Consent codes (Y/N) | 225 | Converted to true/false |
| Two-digit birth years | 97 | Moved back 100 years |
| Names in "Last, First" | 237 | Reordered to First Last |
| Event names | 1,520 | Translated to standard event types |
| Invalid emails | 5 | Set to blank |
| Sensitive notes | 24 | Excluded from load |
| Person records → profiles | 439 → 366 | 73 pairs merged, 6 kept separate |
| Events staged | 1,509 | 1,489 linked by person ID |
| Events held back | 11 | Future-dated |
| Events unlinked | 20 | No usable identifier or unknown person |

## 5. Assumptions to confirm
- All source times are UTC. Please confirm, or give us the clinic time zone.
- The 97 two-digit birth years were moved back 100 years because they read as future dates (e.g. 05/23/63 became 1963). Please confirm these are correct.
- Blank or unclear consent means unknown, not opted in.