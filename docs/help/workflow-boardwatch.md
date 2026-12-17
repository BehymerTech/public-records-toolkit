# Watch a board's meetings for names

**Goal:** know when a public body's meeting names someone in your case (a hire, a supplemental contract, a resignation, a settlement) without reading every agenda and attachment. **You need:** the public meeting portal's address: a BoardDocs site and committee id, or a Diligent Community portal.

## Steps
1. Open **Workflows > Board watch**.
2. Under **Saved searches**, add the names and words to look for. A name ("Orla Quennell" or "Quennell, Orla") is also found as *Quennell, Orla*, *Quennell Orla* and *Orla J. Quennell*, with a hyphen or a space in a double surname, and under the name variants recorded on the Sweeps tab. Words ("settlement agreement") are found as written. Case is ignored. Searches are shared by every watch; **pause** one to stop looking for it.
3. Open **New watch**: a short name, the portal, the site and (BoardDocs) the committee id, and the first meeting date to read (default: 60 days ago). **Create watch.**
4. **Check now.** Each new meeting is filed as evidence: its agenda and every file the agenda links to (HR lists, contracts, exhibits; on Diligent, the Google Sheets the agenda links to), each with its text and SHA-256. The saved searches run over that text.
5. A meeting that mentions a saved search opens a sub-task under the watch's Triage task (`WATCH-<name>`), listing each mention: the search, the file, the page, the line and a link to the source.
6. Set **Check** to *daily* or *weekly* to keep watching.

## How it decides what is new
- After the first check, each check reads meetings from 45 days back to 60 days ahead (agendas are posted before the meeting and amended after).
- A meeting is filed again only when its agenda or its list of files changes; the amended agenda's task says *(amended)*, and a mention already reported is not reported again.
- The first check files up to six meetings (BoardDocs); check again to continue.

## Check your work
- A mention is a name match, not an identification: open the original and confirm it is the same person before relying on it.
- Lines in the mentions have any withheld words ([case rules](workflow-caserules.md)) blanked. Attachments themselves can name students: they stay in the case.
- A scanned attachment with no text layer is filed but cannot be searched until it is read by the OCR tool (Workflows > Connectors, *Read the text of evidence PDFs and images that were saved without it*).
- Documents a portal lists without linking them from the agenda (for example minutes PDFs on Diligent, or BoardDocs library items) are not downloaded.
- No AI reads the agendas: the search is the same every time.

## Related
- [Watch for changes](workflow-monitor.md)
- [Run a staff sweep](workflow-sweep.md)
