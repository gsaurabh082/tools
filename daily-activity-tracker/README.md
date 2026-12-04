# Daybook — Daily Activity Tracker

A small work log for recording Jira work, wiki updates, team activities, meetings, development, and support work.

## Open it from DEV Hub

Start DEV Hub and select **Daily Activity Tracker** in the **Personal** section. DEV Hub launches the tracker as a local service, then opens its page when it is ready. No separate install or server is required.

## What it does

- Records a title, category, date, time spent, Jira reference or link, people/team, and details or outcome.
- Shows today's and this week's activity counts and time tracked.
- Searches and filters by text, category, and date.
- Lets you edit and delete entries.
- Exports your log as JSON and imports a previous Daybook JSON export.

## Storage

Entries are saved in `~/.devhub/daily-activities.sqlite3`, alongside the DEV Hub profile data and outside the synced application folder. Export a JSON backup periodically. Imported records are added to the existing SQLite database; records with IDs already present are skipped. If you used the earlier browser-only version by opening `index.html` directly, open that file once to export its saved entries, then import the JSON from the running DEV Hub tracker.

The local API only binds to `127.0.0.1`; activity data is not sent to a remote service. The font may be downloaded from Google Fonts when you have an internet connection; the app uses a system fallback when offline.
