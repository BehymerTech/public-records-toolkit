# Pull files from a Nextcloud folder

**Goal:** files that you, or people you give an upload link to, put in a Nextcloud folder are filed as evidence automatically, through the same dropbox as an upload. **You need:** a Nextcloud account that owns the folder, and a running case.

## Steps
1. **Make an app password in Nextcloud.** Signed in to Nextcloud, open your avatar > **Personal settings** > **Security**, type a name such as *Case toolkit* under *Devices & sessions*, and press **Create new app password**. Copy the password it shows (it is shown once). An app password can be revoked there at any time without changing your own password.
2. **Enter it in the toolkit.** **Settings** > **API tokens** > *Nextcloud app password*: paste it and save. It is stored privately in the case and never shown again.
3. **Set up the connector.** **Collect** > **Connectors** > *Pull new files from a Nextcloud folder into the dropbox*. Fill in:
   - *url*: your Nextcloud's address, for example `https://cloud.example.org`.
   - *user*: your Nextcloud login name.
   - *folder*: the folder to read, for example `Case dropbox`. If people upload through a **File drop** link, this is the folder that link points to.
   - *after* (optional): `move` (the default) moves each file into a **Processed** subfolder once it is in the dropbox; `leave` keeps it where it is.
4. Under **How often**, choose **Every few minutes** and press **Save config**. Press **Run** once to check it works.

## What happens to a file
- At each check (about every 10 minutes while the server is up) the folder and its subfolders are listed. A file that has not changed for two minutes (*settle_minutes*) and was not pulled before is downloaded, its size checked, and put in the dropbox.
- The dropbox files it straight away, exactly like an upload: duplicate check by SHA-256, text and OCR, emails and zips unpacked, a review task. Its chain of custody says it was pulled from Nextcloud: the server, account, folder, file and when it last changed.
- The file is then moved into **Processed** in Nextcloud (keeping any subfolder), so the folder shows what is still to come. A name already taken there gets *(2)*; nothing is ever overwritten or deleted in Nextcloud.
- Files the dropbox does not read (programs, for example) are left in the folder and listed in the run's result. The **Processed** folder is never read again.
- A file is pulled once. With *after: leave*, it is pulled again only if someone replaces it with a changed file.

## Check your work
- **Collect** > **Workflow pictures** shows the chain *Nextcloud > connector > Dropbox > Evidence*, with the last run. Checks that found nothing new are not added to the run history; the last one still shows as the last run.
- If a run fails it says why: a wrong or revoked app password (make a new one and enter it again), a folder name that does not exist in the account, or a server that could not be reached. A failed check is tried again after 15 minutes, then an hour, then two.
- Your Nextcloud must be reached over **https**; plain http is refused unless Nextcloud runs on this same computer, because the app password would travel unencrypted.

## Related
- [Drop files in and get evidence](workflow-dropbox.md)
- [Watch a public body on a schedule](workflow-monitor.md)
