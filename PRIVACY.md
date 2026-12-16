# Privacy policy: Data Onboarding Agent

Last updated: December 16, 2026

The Data Onboarding Agent is a portfolio demo built by Eric Shia. It is hosted at https://data-on-boarding-agent.streamlit.app on Streamlit Community Cloud. This page explains what happens to data you use in it.

## Demo data

The four demo clients use synthetic data generated for this project. They contain no real people or companies.

## Files you add

- You can add CSV files from your computer, or CSV files, Google Sheets and Excel files from Google Drive.
- On the hosted demo, each browser session works in its own temporary folder. Other visitors can't see your files, results or review decisions.
- That folder is deleted automatically within about 6 hours after your session ends. Nothing is kept beyond that.
- Please use synthetic or test data only. Don't upload real customer data to a public demo.

## Google Drive

- Signing in with Google is optional and only used to add files from Drive.
- The app asks for Google's narrow `drive.file` permission, plus your email address to show who is signed in. With `drive.file`, the app can open only the files you select in Google's file picker. It can't see or open anything else in your Drive.
- The app only reads the files you select. It doesn't change, create or delete anything in your Drive.
- Your Google sign-in is kept only in your browser session's memory and lasts about an hour. It is never written to disk or stored after your session ends.
- The data the app gets from Google is used only to add those files to your session, as described above. It is not shared, sold or used for advertising, and it is not used to train AI models.
- You can remove the app's access at any time at https://myaccount.google.com/permissions.

The app's use of information received from Google APIs adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

## AI processing

- **Demo Replay** (the default) uses saved answers and sends nothing to an AI service.
- **Claude live** sends a small sample of each file (column names and example values) to Anthropic's Claude API to map columns, match duplicates and write the readiness report. Anthropic's commercial terms apply; by default, Anthropic doesn't use API data to train its models. Claude live needs a passcode on the hosted demo.

## Analytics and cookies

The app doesn't use analytics, advertising or tracking cookies. Streamlit Community Cloud, which hosts the app, may keep standard server logs under its own privacy policy.

## Contact

Questions: [Eric Shia on LinkedIn](https://www.linkedin.com/in/ericshia/).
