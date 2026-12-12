---
name: social-capture
description: Fully capture a social media page (or any page that needs a login) in the investigator's signed-in Chrome, recording it with the ArchiveWeb.page extension (.wacz) and harvesting every visible follower, following, friend and post (date, text, tags), then file it as case evidence with the capture date and what changed since the last capture. Use for a Triage task whose ref starts CAP-, for "capture this Facebook / Instagram / LinkedIn / X / TikTok page", or whenever the web capture says "could not be captured programmatically".
---

# Social media page capture (signed-in browser + ArchiveWeb.page)

Why this exists: the web capture workflow cannot read a page that asks for a login. It fails that capture, files nothing, and opens a Triage task `CAP-n` for the AI pass, whose instructions are this skill. Everything that does not need judgment is done by `tools/social_capture.py` and `datastore/socialcap.py` (deterministic, tested). This skill is the browser part.

Targets, in order of value: **followers / following / friends**, **people tagged in posts**, **family relationships stated in posts** ("my son Jaylen Smith"), the post text and dates, locations, hashtags. All of it is a lead for the investigator to confirm in Triage: nothing is added to the case by this skill.

Never: enter a password or code, solve a CAPTCHA, send a friend request, follow, like, comment, message, or change any setting on the site. Read only. If the site asks for a login, a code or a checkpoint, STOP (step 2).

## 0. Inputs
Run every `python3 tools/...` command from the public-records-toolkit folder (the folder this repository is checked out in); `<case>` is the case folder the task belongs to (the one holding `datastore/case.db`). `scripts/` paths are relative to this skill.
From the task's `social_capture` block (or the investigator's message): `url`, `platform`, `last_capture` (date + EV id, or none), `mode` (`full` = first capture, everything visible; `incremental` = go back only to the last capture date), `staging_folder`, `harvest_file`. Optional: the record id the page belongs to (`--entity`). The case folder is the one the task is in. Tools: `python3 tools/social_capture.py plan <case> --url <url>` prints the same block.

## 1. Load the browser tools and open the page in a new tab
`ToolSearch` once for `mcp__claude-in-chrome__*` (tabs_context_mcp, tabs_create_mcp, navigate, javascript_tool, computer, get_page_text, tabs_close_mcp). Call `tabs_context_mcp` first, open a NEW tab (never reuse the investigator's tabs), navigate to the url. No browser tool, or the tool says the browser is not connected: submit a **failed** result: "no signed-in browser available to this AI pass; run this task from a Claude session with Chrome". Do not guess at content.

## 2. Check the login BEFORE rendering or recording anything
Run `scripts/probe.js` with `javascript_tool` on the loaded page. It returns `{logged_in, signals}`.
- `logged_in: true` → continue.
- `false` → STOP. Close your tab. Submit a failed result: "The browser is not signed in to <platform> (signals: ...). Sign in to <platform> in Chrome, then re-queue this task." Do NOT type credentials, do not click Log in. (Also stop on a checkpoint / "confirm it's you" / CAPTCHA page.)
- Also look at a screenshot once: an interstitial ("Continue as ...", cookie banner, "Use the app") may cover the page; dismiss only cookie banners (choose the most private option) and "not now" prompts.

## 3. Start the recording (ArchiveWeb.page)
The extension's buttons are in Chrome's toolbar, which browser automation cannot click. So this step is the investigator's, and the AI pass must have asked for it up front:
- **Attended session** (the investigator is present): ask them to open the capture tab, click the ArchiveWeb.page icon → **Start Archiving** (choose or create a collection named for the case, leave "Autopilot"/auto-scroll OFF), and say "recording". Confirm with a screenshot that the page shows the extension's recording indicator (red badge on the icon is outside the page; the page is reloaded by the extension when archiving starts).
- **Unattended pass** (nobody to click): skip the recording, do steps 4-5, and file with no `--wacz`. The ingest says "no .wacz: page text only" and the task stays open with "full recording still needed". Never claim a .wacz exists that does not.

## 4. Scroll and harvest (the recording captures what the page loads; the harvest reads what is visible)
Feeds drop posts that scroll out of view, so harvest after EVERY scroll. In the tab:
1. `javascript_tool` ← contents of `scripts/harvest.js` (defines `window.__harvestStep()` and `__harvestPeople(kind)` and runs the first pass).
2. **Posts.** Repeat: scroll down (computer `scroll`, 5 ticks), wait 2 s, `window.__harvestStep()`. Stop when ANY of: a scroll adds no new post three times in a row (`reached_end`); the oldest harvested post date is older than `stop_when_posts_older_than` (incremental mode; then do two more scrolls for pinned or reordered posts); 400 posts; 40 minutes. Record which one in `scrolled.reached_end` / `reached_date` / `limit`.
3. Click "See more" on truncated post text when it is only a few (expand, then `__harvestStep()` again). Do not open comment threads unless the post text names a person in them (then note it, do not harvest comments).
4. **People.** Open the Followers, Following and Friends tabs or dialogs the page offers (Facebook: the page's Followers/About > Friends tabs or the profile's Friends tab; Instagram: the followers/following dialogs; LinkedIn: connections only if visible; X: /followers, /following). In each: scroll to the end, calling `window.__harvestPeople("followers")` (or `"following"` / `"friends"`) after every scroll, stop at three scrolls with nothing new. Lists the site hides ("Only visible to friends") are recorded in `notes` and are not an error.
5. Re-run `scripts/probe.js` at the end: if it now says not signed in, the harvest is void (discard it, STOP as in step 2).
6. `javascript_tool`: `JSON.stringify(window.__h)` → write it to `harvest_file` with these keys added by you: `"logged_in": true`, `"captured_at"` (UTC ISO time now), `"platform"` (the name from the plan, e.g. Facebook), `"scrolled": {..., "reached_end": bool, "reached_date": "...", "limit": ""}`, `"notes"`. Remove the helper keys `_k` if you wish (ingest ignores them). Keep `account.name`, `account.handle`, the counts.
7. `python3 tools/social_capture.py check --harvest <harvest_file>` must say `usable: true`.

## 5. Stop the recording and get the .wacz (attended)
Ask the investigator to click the extension icon → **Stop**, then open the extension's main page → the collection → **Download** (a `.wacz`). Ask for the file's path (usually `~/Downloads/<collection>.wacz`). Do not download anything yourself from a page. Confirm the file exists: `ls -l <path>`.

## 6. File it
```
python3 tools/social_capture.py ingest <case> --url <url> --harvest <harvest_file> [--wacz <file.wacz>] --entity <record id> --task <CAP-n>
```
`--entity` is the person, business or social-account record the page belongs to (find it with the plan or by asking); it adds the `captured_page` fact (with the capture date) and lets the links be proposed. Ingest, deterministically: checks the harvest (signed in, not a login wall, not empty) and the .wacz; files the .wacz and a text **capture report** (every follower / following / friend, every post with date and text, one line per tag, one line per relationship statement) as evidence through the normal pipeline; records the capture date; compares with every earlier capture (table `social_items`) and marks what is new; proposes links to records the case already holds (Followed by / Follows / Friends with / Tagged in a post by / Family: <relation>), each quoting the report, all waiting for the investigator. It prints the EV ids and counts.

## 7. Judgment (the AI part), then submit
Read the report evidence ingest named (`report_ev`). Add, as proposals for the task, only what the text states:
- family relationships ("my wife", "proud of my daughter Maya Roe") naming a person the case holds → link `Family: <relation> (stated in a post)`, confidence `medium`, quote the report line;
- tagged people and friends who match case records but differ in spelling (nicknames, maiden names) → say so in the write-up and propose at `low`;
- anything that contradicts a record in the case (employer, school, location, dates): state it plainly.
Never propose from a name alone; a common name is `low`. Use the sweep's proposal format with `evidence` = the report's EV id and an exact quote ≥15 characters from it.
Submit the task result (write-up: what was captured and when, mode full/incremental, counts, what is new, what is limited (hidden lists, no .wacz, stopped at limit), what the investigator should check) with `ai_sweep.py submit`, so it returns to Triage for review.
Close your tab (`tabs_close_mcp`).

## Incremental captures (the next time)
The workflow hands the page over again (or run `python3 tools/social_capture.py queue <case> --url <url> --entity <id>`). `plan` then says `mode: incremental` and the last capture date. Posts: scroll back to that date and a little beyond. People lists: always re-read in full (people leave and join; ingest marks `[new]`). Each capture is filed as its own evidence item with its own date, so the history builds up: the first is complete, each later one holds what changed.

## Limits to state, never hide
Only what is visible to the signed-in account (not private posts, hidden lists, other people's stories); the page as of the capture date; text and tags as shown (names are display names, not verified identities); the account used to sign in sees the site's own personalisation. Capturing may be restricted by a site's terms: the investigator decides whether to proceed. Do not share or publish the .wacz.
