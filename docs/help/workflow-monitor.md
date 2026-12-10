# Watch a public body on a schedule

**Goal:** be told when a board posts a new meeting, agenda or minutes, without remembering to look. **You need:** a saved connector config ([first case](workflow-first-case.md)).

## Steps
1. Open **Connectors** and your saved config.
2. Change the dates to relative ones so every run asks for a current window: *from* `{today-30d}`, *to* `{today+90d}`.
3. Under **How often**, choose **Daily** for a meeting schedule or **Weekly** for agendas. The choices are limited to what the source asks for; monthly suits slow-changing sources.
4. **Save config.** The server checks every 10 minutes while it is running. For a server that is not always on, use `python3 -m runner.schedule <case folder>` from cron.
5. Look at **Board notes** (filter by date) for new meetings; the Connectors page shows last run, next run and any failure.

## Check your work
- A failed run is retried after 6, 12, then 24 hours and shows its error on the page.
- Scheduled runs create a new evidence item each time; that is the record of what the site said on that day.
- Restricted connectors never run by themselves; they need you to accept their terms each run.

## Related
- [Connector contract](../contracts/connector.md)
