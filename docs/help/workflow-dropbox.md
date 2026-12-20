# Drop files in and get evidence

**Goal:** turn a PDF, a scan, an office document or spreadsheet, an email, a text file or a recording you were given into a searchable evidence item with the original kept untouched. **You need:** a running case (the dropbox is created the first time you open Workflows).

## Steps
1. Open **Collect** (the Dropbox tab).
2. Drop one or more files on the **Dropbox** box (or click it to choose files, or paste a copied file). PDFs, images (PNG, JPEG, TIFF), text or Markdown files, office files (Word, Excel, PowerPoint, OpenDocument and RTF; older .doc, .xls and .ppt files need LibreOffice on this machine), saved web pages and captures, emails (`.eml`, and Outlook `.msg`), and audio or video recordings (transcribed on this machine once speech to text is set up: see [Transcribe audio and video](workflow-transcribe.md)) are accepted.
3. **An email** (`.eml` as most mail programs save it, or Outlook's `.msg`) is filed as one evidence item titled with its subject, sender and date, holding the original file and its text: From, To, Cc, Date, Subject, the list of attachments and the message. Then each attachment goes through the dropbox as if you had dropped it, and its chain of custody names the email and the email's evidence item. A message attached to the email is filed the same way, with its own attachments. Small pictures in the message body (logos, signature icons) are not kept; attachments the dropbox does not read are listed in the log. To save an email: in Outlook, drag it to a folder (a `.msg`); in Gmail, open it, *More* > *Download message* (a `.eml`); in Apple Mail or Thunderbird, *File* > *Save As*.
   **A news article** (a page saved or printed from a news site, or a web capture of one) is titled with the outlet, the article's date and its headline, for example *Northwind Gazette, Dec. 18, 2026: "Board member barred from permit"*, whatever the file was called. The headline comes from the page's or PDF's own title, with the site's name taken off, and is used only when it also appears in the article; the date is the one printed on the article. The item's summary gives the article's address. A few national outlets are known already; add your case's local papers, stations and any blog you treat as news in the case's `config/news-sites.yaml`, one line each, such as `northwindgazette.com: Northwind Gazette`.
4. Watch the file move: *waiting*, then *filed*. It takes seconds for a text PDF, a few seconds a page for a scan, and about a tenth of its length for a recording.
5. Open the **Evidence** link in *What happened* to read the text and open the original.

## What happens to the file
- **Read.** Each page's text layer is used if it has one. A page with almost no text (a scan) is turned into an image and read by OCR on this computer; nothing leaves it.
- **Kept.** The original is copied byte for byte into a new evidence item with its SHA-256, and the extracted text is saved beside it so Search can find it.
- **Filed.** The file moves to `dropbox/processed/` named `EV-NNNN--original name`.
- A file with the same content as one already filed (checked by SHA-256 against every evidence file, however it was filed, and against files being processed right now) is not read and not stored again: it is removed from the inbox and the log notes it as a duplicate, with the evidence item it matches. A file that cannot be read goes to `dropbox/failed/` with the reason; fix or replace it and press *try again*. A saved web page whose text is only a server's error or a bot check ("403 Forbidden", "404 Not Found", "Too Many Requests", an access-denied or Cloudflare page) goes there too, because it shows nothing about the subject: capture the page again later, or save it from a browser that can open it.
- Evidence filed before a file type could be read (old spreadsheets, web pages, JSON exports, scans) is read by **Read the text of evidence saved without it** (Collect > Connectors): it adds the text of every original that has none, so Search and the AI pass see it. Schedule it daily to catch anything new.

## Check your work
- OCR can make mistakes. The evidence page says how many pages were read from a text layer and how many by OCR; check the original before quoting a scanned page.
- New evidence from the dropbox starts at tier T3 (unverified). Raise the tier once you know where the file came from.
- **Names in the case.** Where the text prints the exact full name of one person or business the case holds, the item is noted on that record as a *mention*. A name is not identity: if an address printed with a person's name is somewhere the record has never been (a different ZIP code, or outside the case's area), or the document gives a different middle name, the mention is left out and the evidence summary lists it under *Same name, probably someone else*, with the reason. Check those by hand when they matter.
- A capture made with a saved login whose text may still hold the account's own chats or notifications is not matched: its summary says *not matched yet*. Read the text, then press **Match names now** on the evidence page.

## See and change the workflow
The picture under **Workflow pictures** is generated from `config/pipelines/pdf-dropbox.yaml` and the connectors it names, so editing that file (for example adding a step) changes the picture. The same page shows every saved connector config as a chain from source to evidence to records, with its schedule and last run.

## Related
- [Pull files from a Nextcloud folder](workflow-nextcloud.md): files put in a Nextcloud folder come through this dropbox automatically
- [Start a case and collect your first records](workflow-first-case.md)
- [Watch a public body on a schedule](workflow-monitor.md)
