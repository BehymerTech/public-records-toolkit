# Share findings with someone

**Goal:** give an editor, lawyer or colleague the facts and the documents behind them, in a form they can check. **You need:** people, facts and evidence in the case.

## Steps
1. Open a person and choose **Share**, or open **Share** and search for people to add.
2. Tick the facts to include (the box in the header ticks them all). Each fact carries its evidence id.
3. Open **Connections** under the person to share some of their connections (who they are tied to, how, and how well documented). A ticked connection brings only the evidence recorded as establishing it, not every document its notes mention, and its notes stay in the case. Rumored connections are labelled as rumors. Connections you do not tick, and their evidence, stay out.
4. Decide whether the original documents the facts cite should come along. Full dates of birth are left out unless you tick the box; a birth year is shared like any other fact and is usually enough to tell two people apart. A web capture (.wacz) over 100 MB is left out, and the summary names it with its size and hash; tick **include large web captures** to send it.
5. **Build preview** and read it as the recipient would.
6. Send it yourself: **Download bundle** and attach the zip, **Copy summary**, **Open in my email app** (the summary only; attach the zip by hand), or **Share from this device** on a phone or tablet.

## Check your work
- The bundle holds `SUMMARY.md`, `MANIFEST.csv` (a SHA-256 for every file) and `originals/`, where every file keeps its original name (a repeated name gets " (2)" before the extension). `MANIFEST.csv` shows which evidence item each file came from. The recipient can re-hash the files to confirm nothing changed.
- Confirm the recipient should have this and that the sources allow redistribution. The toolkit sends nothing and cannot take it back.

## Case rules
Records with a [case rule](workflow-caserules.md) are handled by it: an internal-only record stops the share, a reference-only item is listed with its source but its files stay in the case, a counsel-first or ask-first record needs a typed sign-off, rumors are labelled, withheld words are blanked and withheld kinds of fact are left out. The preview says which.
