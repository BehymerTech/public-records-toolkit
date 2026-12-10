# Back up the case automatically

**Goal:** keep a few recent, restorable copies of the case without remembering to. **You need:** nothing extra; the backup connector ships with the toolkit.

## Steps
1. Open **Connectors** and choose **Back up the case**.
2. Name it (for example `backup-nightly`), set *Run automatically* to **daily**, and set the time (for example 02:00, this computer's local time).
3. Leave *keep* empty for 3 copies, or enter a number. Optionally set *dest* to a folder on another disk.
4. Save. Press *Run now* once to see the first backup.

## What a backup holds
A folder `backups/backup-YYYYMMDD-HHMMSS/` with the database (copied so it is consistent even while the web server is running, then checked), your settings (`config/`) and photos. Add `evidence` or `dropbox` to *include* to copy those as well. They can be very large, so the first copy is slow; after that, files that have not changed since the previous backup are linked to it instead of copied, which keeps a nightly run quick and uses little extra disk. After a good backup the oldest copies beyond *keep* are removed. Only folders the connector made are ever removed.

## Restore
Stop the web server, copy `case.db` from the backup over `datastore/case.db`, start the server again. Copy `config/` or `photos/` back the same way if you need them.

## Check your work
- *Workflows* shows the backup as a chain (this case, the connector, the backups folder) with its last run and next time.
- A backup on the same disk protects against mistakes, not a failed disk: use *dest* for another drive.

## Related
- [Watch a public body on a schedule](workflow-monitor.md)
