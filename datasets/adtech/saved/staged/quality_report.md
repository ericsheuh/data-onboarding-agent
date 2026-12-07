# Data Readiness Report: Ad Tech Demo

## 1. Bottom line
We are close but not ready for full go-live. The pipeline ran cleanly and 1,888 of 2,194 staged events are linked to profiles. Two things block activation: 25 profiles have unknown consent and must stay out of audiences, and 306 events can't be linked to anyone. We can go live for the remaining profiles once the customer answers the items below.

## 2. Needs the customer's action (ranked by go-live impact)

1. **Consent unknown: 25 profiles.** Opt-in is blank, and we have not assumed it. Without it we can't legally activate these people. *Ask:* send the consent status (granted or denied) and its source for each flagged profile.
2. **Unlinked events: 306.** These have no usable identifier or belong to an unknown person, so their conversions can't be attributed. This includes 15 rows with invalid hashed emails, and the examples are 63 characters, one short of a valid SHA-256 hash. *Ask:* re-send those rows with valid SHA-256 hashes, raw emails, or a customer ID that exists in the CRM file.
3. **Missing email: 25 CRM records.** These people can't be matched by email, which limits matching and activation. *Ask:* provide emails where known, or confirm they don't exist.
4. **Held-back events: 26.**
   - 17 have timestamps in 2027 (for example 2027-03-07), so they would distort reporting windows. *Ask:* send the correct dates.
   - 9 are negative purchase amounts with no refund flag (for example USD -441.06). *Ask:* confirm whether these are refunds, and if so flag them.
5. **Invalid emails: 5 records.** They look like domain typos (`gmial.com`, e.g. david.walker54@gmial.com). Mail to them would bounce and they won't match. *Ask:* confirm we should correct them to `gmail.com`, or send the right addresses.

## 3. Needs our team's decision

- **Duplicate pair awaiting review: Willie Padilla / Willie Padilla - claude (medium confidence).** Name, phone, state and postal code match, and one record simply lacks an email. *Recommendation:* approve the merge. The only risk is a phone shared in a household, and an identical full name makes that unlikely. If we want certainty, add a one-line check to the customer ask.
- **Go-live scope.** *Recommendation:* go live for consented profiles, and hold the 25 consent-unknown profiles and the 26 held-back events until the customer replies.

## 4. What the pipeline resolved

| Item | Count | What was done |
|---|---|---|
| Dates not ISO 8601 | 2,650 | Converted to ISO 8601 |
| Amounts stored as text | 942 | Converted to numbers |
| Phone formats | 730 | Converted to E.164 |
| Consent codes | 405 | Converted to true/false |
| Event names | 1,203 | Translated to standard event types |
| State names | 287 | Converted to 2-letter codes |
| ZIPs missing leading zero | 90 | Padded to 5 digits |
| Emails with uppercase or spaces | 3 | Lowercased and cleaned |
| Duplicate pairs | 9 of 10 | Merged; 430 records became 421 profiles |
| Events staged | 2,194 | 26 held back |
| Events linked by hashed email | 1,588 | Linked to profiles |
| Events linked by phone | 300 | Linked to profiles |

## 5. Assumptions to confirm

- **Time zone:** all source times were treated as UTC. Please confirm, because a different zone shifts event dates and attribution windows.
- **Consent mapping:** we read "granted" and "yes" as true and "denied" as false. Please confirm this covers every code used.
- **ZIP codes:** we assumed 4-digit ZIPs lost a leading zero (for example 7873 became 07873).
- **Phone numbers:** 10-digit numbers without a country code were converted to E.164. Please confirm the country.
- **Event names:** please confirm the mapping of AddToCart, Purchase, Lead and the other event names to our standard types.
- **Custom fields:** please confirm `loyalty_tier` (profiles) and `device` (events) are the fields you expect.