# Build a packet for counsel or a reporter

**Goal:** hand someone outside the case a report of chosen findings that they can check for themselves: each finding with its sources, and every cited record with where it came from, its SHA-256 fingerprint and its chain of custody. **You need:** findings that cite evidence (EV ids).

## Steps
1. Open **Release > Packet from findings**.
2. Find findings by a name or words from the finding and add them in the order they should appear (**add all** takes every match).
3. Give the packet a title, say who it is for, and write an opening paragraph if you want one. Tick **include the original documents** to put the cited files in the packet.
4. **Preview.** The report appears as it will be written. If a [case rule](workflow-caserules.md) stops something, take it out; if one needs a sign-off, type who cleared it and preview again.
5. **Save packet.** It is kept in the case under `packets/` and listed below: download the zip, open the PDF, or take the Markdown.

## What is in the zip
- `REPORT.md`, `REPORT.html` and `REPORT.pdf`: the findings, numbered, each with its subject, category, status, detail, the claims resting on it and its sources as E1, E2 ...; then the evidence appendix (title, type, tier, source, collection date, the SHA-256 of each original and its chain of custody); then anything cleared by a sign-off.
- `CUSTODY.csv`: every custody event of every cited item. `MANIFEST.csv`: every file in the zip with its SHA-256.
- `originals/`: the cited files, named `E1-<file name>`, when asked for. An original whose text holds a withheld word stays out, and the report says so.

## Check your work
- Building a packet adds an *exported* event to each cited item's chain of custody, naming the packet.
- The PDF is printed by Chrome or Chromium when one is installed; without it the packet has HTML and Markdown (print the HTML to PDF from any browser).
- Nothing is sent: you hand the packet over yourself.

## Related
- [Share findings with someone](workflow-share.md)
- [From evidence to findings to claims](workflow-findings.md)
